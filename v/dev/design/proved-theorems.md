# Proved theorems

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>

Each of sverify's guarantees rests on Lean theorems, given here under their Lean names. [How it works](how-it-works.md#what-is-proved) keeps to the user's terms. [The proof map](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md#the-guarantees-and-their-theorems) names every guarantee with its theorem, its layer and its module. The sections below explain the main ones.


# Contracts

[`Contracts.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/Contracts.lean) is an abstract interpreter over `Rel`. Each column gets an `AVal`, a set of possible values. An `AVal` records whether the column can be NULL, an integer interval, the possible booleans, and whether the column can be a string. When the strings are few, at most `strCap` (64), the `AVal` lists them; past that it allows any string.

- `Expr.abs_sound`: abstract evaluation of expressions is sound, including SQL's three-valued `AND`/`OR`, NULL-propagating arithmetic and comparisons.

- `Expr.refine_sound`: a row that passes a filter satisfies what the condition says about its columns.

- `Expr.factsOf_sound`, `Rel.facts_sound`: relational facts (`x − y ∈ [lo, hi]`, `x ≠ k`) taken from filter and join conditions hold on every output row. They survive projections, emits, joins, NULL padding and unions. A fact `holds e` keeps a whole condition: a conjunct of a precondition, or of a filter or inner join condition (`Expr.conjuncts_sound`). Projections rename its columns (`Expr.eval_mapFields`). A left join drops the facts about its right side, since NULL padding may break them.

- `Expr.refineOr_sound`, `useFacts_sound`: take a row on which `p OR q` is TRUE, where the columns' description rules out a TRUE `p`. Then `q` is TRUE on that row, so `q` refines the columns. A `CASE` whose condition is decided is its branch. `Rel.aeval` applies the whole conditions at each table and filter. `Expr.absD` applies them in each `CASE` branch and on the right of each `OR`. A projected condition that is a `holds` fact is TRUE (`Expr.absF_sound`).

- `Expr.absD_sound`: evaluating expressions with those facts is sound. The facts sharpen `x − y`, `x < y`, `x = y` and `x = k`. Each `CASE` branch is evaluated knowing whether its condition is TRUE. `Expr.cstr_sound` turns `IS NULL` and comparisons with constants into constraints on the tested expression (or its negation). `Expr.refineNeg_sound` refines columns where a condition is not TRUE. This is how `clip`, [abs](../reference/types.Within.md#sverify.types.Within.abs), [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) and [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) get their bounds.

  `Expr.refine_sound` also covers `OR` and `IS NULL`. So a filter `x IN (1, 2, 3)` gives `x ∈ [1, 3]`, and `x IS NULL OR x >= 0` gives "NULL or ≥ 0". `p OR q` is evaluated with `q` refined where `p` is not TRUE, also when `p` may be NULL (`orSplitNull`). This proves `x >= 0 OR x IS NULL` for a nullable `x`.

  A string constant is that one string. `s = 'k'` and `s IN ('a', 'b')` narrow a column to those strings, and `s <> 'k'` and `NOT IN` take them out. `CASE`, `COALESCE` and `UNION ALL` join the sets (`AVal.strs`). So a filter `status <> 'cancelled'`, over a source whose [status](../reference/Node.status.md#sverify.Node.status) is one of four strings, proves `status IN ('placed', 'shipped', 'returned')`.

- `Rel.keys_sound` ([`Keys.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/Keys.lean)): derived keys hold. No two output rows agree on them.

- `Rel.optimize_sound` ([`Semantic.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/Semantic.lean)): the rewrites a contract's keys and facts allow keep a plan's rows, on data that meets the preconditions. The rewrites are these:

  - A `DISTINCT` or measure-less `GROUP BY` over a key is removed, and so is the `DISTINCT` of `COUNT(DISTINCT id)` with `id` a key.
  - A filter the preconditions imply is removed; one they rule out empties the plan.
  - A left join on a NOT NULL foreign key (`sv.references`) becomes an inner join, and so does one under a filter that rejects its padded rows.
  - A join whose condition hits a key of the right side is removed when nothing reads the right side's columns (for an inner join, given a NOT NULL foreign key).
  - A `GROUP BY` column that the other grouping columns determine moves into a `MIN`. The functional dependencies come from keys and equalities (`Rel.fds_sound`).
  - A `GROUP BY` of left columns over a join on a key of the right side is computed before the join (eager aggregation).

  `sv.verify(...).rewrites` names the rules applied, and [Report.run](../reference/Report.run.md#sverify.Report.run) takes the rewrite where its gate lets it ([Optimizations](optimizations.md#when-an-engine-runs-a-rewrite)).

- Key rules for ASOF, all in `Rel.keys_sound`:

  - `ROW_NUMBER()` with the partition columns is a key (`windowRows_rowNumber_key`).
  - A column `$i + c` of a non-NULL integer column can stand in for it in a key.
  - A filter `$i = k` drops `i` from keys.
  - For inner and left joins, join keys drop the right-key columns that the condition ties to the left side (`a.device = b.device`).
  - Take a key of each branch of a `UNION ALL` with a column whose values the branches cannot share (a constant tag, a `GROUPING` level). It is a key of the union (`AVal.disjoint_ne`).

- `window_tiebreak`, `Rel.window_deterministic` ([`Keys.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/Keys.lean)): when a window's partition and sort columns contain a key of its input, every arrangement of the input sorted by the window's keys gives the same rows as `Rel.eval`. So the proofs describe what an engine computes, however it breaks ties.

- `orderFact_sound`, `winFacts_sound`, `WinFn.abs_sound`: what is known about `LAG`/`LEAD`/`ROW_NUMBER` columns holds; a rank is at most the rows of the window's input (#4676). Strict order uses an oracle that says which windows have a key (`WindowKeys`). `Rel.keyedWindows_soundAll` proves the oracle computed from `Rel.keys` right, and `contract_sound` asks for that oracle.

- `IoT.window_complete` ([`Completeness.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/core/Sverify/Core/Completeness.lean)): the converse of the contracts. If both sensors have valid readings at `t` and `t + 60`, the window at `t` is in the output, so no window is lost. The proof is built from one membership lemma per operator.

Sverify models doubles as exact integer codes, each double a multiple of 2⁻¹⁰⁷⁴, `-0.0` and the negative NaN included. Timestamps are microseconds. [`Float.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/core/Sverify/Core/Float.lean) and [`FloatFormat.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/core/Sverify/Core/FloatFormat.lean) hold the model. `+ − × ÷` compute on the codes: the exact result, rounded once ([exact, rounded once](../semantics/portable-semantics.md#floating-point), [`FloatArith.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/core/Sverify/Core/FloatArith.lean)). The conversions between codes and native floats are trusted code. `pow`, `log` and the other libm functions use them.

- `Rel.aeval_sound`: every row a well-formed plan produces is described by `Rel.aeval`.
- `Rel.colExprs_eval`: a precondition plan (`orders.select(cond, ...)`) computes its conditions row by row. So "all its columns are TRUE" is the precondition.
- `Rel.colExprs_pass_iff`, `Request.tableCheck_pass_iff`, `checked_requires_rows` ([`InputChecks.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/SubstraitLean/InputChecks.lean)): a result the reference allows for such a plan has every value TRUE exactly when its table meets its conditions. The checker gives one such plan per table, with all of the table's preconditions as columns, as `input_checks`, so runs of them that pass give every table's preconditions (#4641, T8).
- `contract_sound`: suppose every input row matches its schema and satisfies its preconditions. If every column of the postcondition plan is certainly TRUE, then every output row satisfies every postcondition.

Two parts are trusted: the schema description taken from `baseSchema` types and nullability, and the JSON plumbing.


# Composition

[`Compose.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/Compose.lean) builds on `contract_sound`, `Rel.keys_sound` and `Rel.delta_correct`, with no induction over plans:

- `Triple.compose`: Hoare triples over queries compose. `{P} g {Q}` and `{Q} f {S}` give `{P} f ∘ g {S}`, where `f ∘ g` reads `g`'s output as one of its tables. `Triple.of_contract`, `Triple.of_keys` and `Triple.of_aeval` turn what the checker proves into triples. Triples speak of one evaluation (`Query.out`) of each step. `verified_after_allowed` in [`SubstraitLean/Compose.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/SubstraitLean/Compose.lean) states the rule over every result the reference allows: where the link `linkB` holds, a postcondition verified for the consumer holds after the producer.
- `RowsSat.update`, `KeyOn.update`, `Spec.update`: a table's contract survives a batch if two things hold. The inserted rows satisfy the row conditions, and their keys clash with neither each other nor the kept rows. `Triple.maintained`: a contracted view's guarantees then hold in the new state.
- `Rel.chain_sound`: say a view reads another view's materialized result and gets that view's delta-plan output as its change table. Then its own delta plan is correct (DBSP's chain rule). `Rel.stack_sound` holds for any upstream change. `ZSet.diff_correct` shows a recomputed view's `new − old` is one.
- `RowsSat.project_iff`: a condition holds on rows pruned to the columns it reads, its fields moved to their new places, exactly when it holds on the full rows. `Post.holdsOn_project_iff` says the same of a postcondition (#4641).


# Runtime errors

[`Safety.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/Safety.lean) proves that a transformation runs without runtime errors, or reports what may go wrong. [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) reports these as `may fail: …` (a [VerificationError](../reference/errors.VerificationError.md#sverify.errors.VerificationError) from `@sv.transform`). A `SUM` that may overflow is assumed to fit, and the report says so: `assumes: sum(…) fits 64 bits in every group (checked at run time: the job raises if it does not …)`, or `fits DECIMAL(38, 2)` for a decimal `SUM`. With `on_inferred="off"` it is an error.

- Errors, where the engines fail:
  - integer division or remainder by zero, and `MIN / -1`;
  - integer `POWER` with a negative exponent or a result outside 64 bits;
  - `CAST(double AS BIGINT)` of NaN, ±∞ or an out-of-range value;
  - a regular expression that may not compile;
  - calendar functions outside the portable profile's timestamps, 0001-01-01 to 9999-12-31: [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part), [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) to a week or longer, `date_bin`, `strftime` and adding months.
- `+`, `-`, `*` and negation leaving their declared width (64 bits, or narrower integers) are errors too, and so is [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) to a day or less below `-2⁶³` µs. The portable semantics raises there.
- An integer `SUM` leaving 64 bits, or a decimal `SUM` leaving its precision (`Measure.sumOk`), is ruled out under two conditions. The plan bounds a group's rows (`Rel.maxRows`: a `VALUES` list, a `FETCH` count), and the argument's range bounds each value (`Measure.sumFits`). Row caps on the inputs count too ([`Rows.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/Rows.lean)). A capped read is a `FETCH` (`Rel.capReads`). A join on a key of its right side is capped by its left side (`Rel.capJoins_eval`). The plan's `SUM`s are decided on the capped plan, and every other issue on the plan as it is (`Rel.issuesCapped_sound`). Elsewhere the fit is an inferred assumption (`Rel.SumsFit`, `Rel.noIssue_of_sumsFit`), which the SQL checks on the data while the job runs. On data where the `SUM`s fit, a plan whose `SUM`s are cut to their types gives the same rows (`Rel.cutSums_eval`), so an issue only such a `SUM`'s value could cause doesn't happen (`Rel.mayIssuesFit_sound`, `check_unmarked_issues_sound`).
- Bounds that rule out overflow are inferred ([`Infer.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/Infer.lean)). The range analysis runs backwards from each overflow `Rel.mayIssues` reports, down to base-table columns. It passes through projections, filters, joins and `MIN`/`MAX`. The same inference gives the ranges of codes that rule out domain errors, casts out of range, string lengths and decimal precision. It also gives the value a divisor's column must not hold. The inference is untrusted and has no proofs. Its bounds are added to the preconditions and the contract is proved again (`contract_sound`, `Rel.mayIssues_sound`), so a wrong bound only makes that proof fail. On the data the bounds are checked like any precondition.
- `Rel.mayIssues_sound`: every issue that can happen on any input is reported. Guards are understood where every engine respects them: in a `CASE` branch (and so `NULLIF(b, 0)`), or in a filter below a projection. Engines don't respect them in the same `AND`, nor in an earlier filter. An engine may merge filters (`Rel.loose`), so `t.filter(n != 0).filter(q % n > 1)` can fail.
- `FloatCode.floor_mono`, `round_mono`, `toInt?_mono`, `toInt?_of_range` ([`Rounding.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/core/Sverify/Core/Rounding.lean)): `FLOOR`, `CEIL`, `ROUND` and the cast to `BIGINT` are exact on double codes and monotone. So `amount ∈ [0, 100]` proves `amount.round()` is an integer in `[0, 100]`, and the cast safe.
- Abstract rules for truncating `/` and `%` (`divBound_sound`, `modBound_sound`) and for squares (`powAbs_sound`).
- `Time.monthIndex_spec`, `Time.trunc_mono`, `Time.year_mono` ([`Time.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/core/Sverify/Core/Time.lean)): every day lies in the month the calendar arithmetic computes. So years and truncations grow with the timestamp. `ts ∈ [2024-01-01, 2025-01-01)` proves `ts.year() == 2024` and `ts.truncate("M") >= 2024-01-01`. The other parts have proved ranges (`day` in `[1, 31]`, …). [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part) is `NULL` outside the years ±262142.

When an engine evaluates an expression is trusted (`Rel.HasIssue`). `CASE` is lazy, `AND`/`OR` are not, and filter and join conditions may run before the filters below them ([What is trusted](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md#what-is-trusted)). `python/tests/test_numeric.py` runs the plans on DuckDB on random data and checks they only fail where an error was reported. `BIGINT` and timestamp columns are taken to hold 64-bit values (from the schema). Arithmetic on narrower integers is checked at their declared width.


# Incremental view maintenance

Table updates are Z-sets: rows with signed weights, where a deletion has weight `-1` and an update is a delete plus an insert. This follows DBSP (Budiu et al., VLDB 2023). The linear fragment, `Rel.Incremental`, covers every operator except left, semi and anti joins, `DISTINCT`, aggregates, fetch, windows and unnest. Of these, semi and anti joins, `DISTINCT`, and most `COUNT`, `SUM`, `AVG`, `MIN`, `MAX` and statistical aggregates per group are maintained from a state of their own ([section 6 of the optimizations note](optimizations.md#6-incremental-maintenance)). For the rest, refresh recomputes the touched groups, partitions or frames, or the whole view. [The guide](../examples/how-to-nodes.md#nodes-composing-storing-refreshing) says what refresh maintains.

- `Rel.zeval_add`: `Q(D + ΔD) ~ Q(D) + ΔQ`. Filter, project, emit, sort and union are linear (a sort only orders the bag). Cross and inner join use the bilinear rule `Δ(A×B) = ΔA×(B+ΔB) + A×ΔB`.
- `Rel.delta`: compiles a plan into a delta plan, an ordinary `Rel` that reads the old tables and the change tables (`δ t`, e.g. `orders$delta`). `Rel.delta_correct` proves it computes exactly `ΔQ`. A virtual table never changes, so a join with one has a single term (`Rel.delta_evalK_nil`).
- `Rel.incremental_sound`: combines the two, so old result + delta-plan output = full recomputation.
- `Rel.zeval_lift`: with all weights 1, Z-set evaluation equals the bag semantics `Rel.eval`, so the two models agree.
- `Rel.zeval_terms`: a plan's result is the concatenation of its union-free terms' results (`Rel.terms`), for an engine that runs the terms one by one.
- `Rel.weighted_eval`: running the weight-column encoding (`Rel.weighted`) on an ordinary bag engine gives exactly the Z-set result, with each weight as a trailing column. Old tables get weight 1, and joins multiply weights.
- `Rel.zeval_prune`: take a stored table pruned to the columns the view reads (`Rel.colsOf`, checked by `Rel.readsOnly`) and consolidated. It gives every row of the view its weight. The plan reads the pruned table through one [emit](../reference/openlineage.Lineage.md#sverify.openlineage.Lineage.emit) that puts NULL in the dropped columns. `Rel.incremental_sound_prune` carries the delta rule to that store (#1329).
- `Rel.allowedI_mask`: setting the columns a plan doesn't read to NULL changes no result it allows, under any engine's table. It covers aggregates, `DISTINCT`, semi and anti joins too (`Rel.prunable`), and `Rel.allowedI_prune` says the same of a store without those columns (#6584).

Equivalence is `List.Perm`, which never cancels `+1` against `-1`. That makes it stronger than Z-set equality, so the results also hold under consolidation. `Examples.lean` runs a delete, an insert and an update through a filter/project plan and an inner join where both sides change.


# Table formats

[`TableFormat.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/TableFormat.lean) covers what `sverify.io` takes from Delta Lake and Iceberg, with the format's part as explicit hypotheses:

- `Rel.zeval_weight_congr` (`Incremental.lean`): on the incremental fragment, Z-set evaluation only depends on the tables' weights. A change feed deletes and re-inserts rows. So the old table plus the feed is not a permutation of the new table; the two are only equal in weights.
- `Rel.cdf_sound`: say the feed turns each old snapshot into the new one up to weights (`ChangeFeed`, trusted), and is loaded as the change tables (`hδ` of `Rel.delta_correct`). Then the old view plus the delta plan's output has the weights of the view on the new snapshot. `ChangeFeed.of_diff`: the diff of two snapshots is such a feed, so the fallback needs no trust in the feed. `ChangeFeed.of_changed_files`: so is the diff of only the files that changed, if the unchanged files are the same rows in both snapshots.
- `stats_table`: with correct per-file statistics (`ColStats.Correct`, trusted), every row of the table lies in the join of the files' bounds.
  - `stats_append`: the files an append added bound its rows.
  - `stats_bounds`: that bound is the `IS NOT NULL AND c >= lo AND c <= hi` fact handed to the contract checker.
  - `stats_fact`: with NULLs or a missing side, the fact is `c IS NULL OR (…)`.
  - `stats_all_null`: files that are all NULL give `c IS NULL`.
- `prune_sound`: filtering only the files that are not skipped gives the same rows as filtering the whole table. This holds if no row of a skipped file makes the filter TRUE, which the checker proves from the file's statistics.

All proofs depend only on Lean's standard axioms (`propext`, `Classical.choice`, `Quot.sound`) and the facts that [What a result rests on](trusted-base.md#trusted) lists as trusted. Several bounds need no further axiom:

- The bounds of `SUM` and `AVG` of doubles are theorems about the correctly rounded sum (`floatSumCR_mem`, `floatAvgCR_mem`, `floatSumCR_sign`). So is the bound of a sharded `SUM` (`floatSplit_sum`).
- The statistical aggregates are the exact moments rounded once.
- One double `+`, `-`, `*` and `/` is the exact result rounded once. Its bounds are theorems in `FloatArith.lean`: `add_scaled`, `sub_scaled`, `mul_scaled`, `div_scaled`, `div_scaled_err`, and the signs `add_nonneg`, `mul_nonneg`, `div_nonneg`. So a sharded `AVG`'s division needs no axiom either.

The one axiom left is `exp_fin` in `Safety.lean` (libm's `exp`). The `float-bounds/` package ([Float error bounds](float-bounds.md)) also proves the bounds over the reals with Mathlib, kept out of the core build. Its `core_div` states `div_scaled_err`.
