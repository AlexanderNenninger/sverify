# Decisions

The decision log of sverify's semantics, for contributors: each choice the
reference, the core and the profiles make, with when and why it was made.
[core-semantics.md](core-semantics.md) is the design they apply to, and
[portable-semantics.md](portable-semantics.md) states the resulting
behaviour for users, without the history.

A decision that a later one corrects or replaces, in whole or in part, carries
a dated `Amended`, `Correction` or `Superseded` line under its heading, with
a link to the later decision, and its text above that line is the history. The
text of the later decision is the live rule, and each rule is stated there once.

Every decision after D49 ends its section with a line, `Recomputes sinks: yes`
or `Recomputes sinks: no`. A decision that changes a value of the reference or
narrows what it allows says yes, and its D-number goes into
`MEANING_CHANGES` (`python/src/sverify/incremental.py`), which the plan digest
a sink records hashes in: the sink is then recomputed once. A decision that
only opens a choice says no, since the stored rows stay among the allowed
results. `tests/test_plan_digest.py` checks the lines against the record.


Decided on [#562](https://github.com/AlexanderNenninger/sverify/pull/562):
D6 as the first draft's alternative, the others as it recommended.
D9 and the decisions after it were made after #568's classes and #577's translation policy.

### D1. Where the tables live

Lean is the source; Python mirrors it, and a test compares the two, as
`tests/test_black_box.py` does for the black boxes. Lean proves the
refinement by `decide` on its own table, so the proof depends on no parser
and no generated module.

### D2. Raises in the core

The core allows raising everywhere, as the reference's correctness does
today, and each profile states its raise set. It keeps principle 4 and
admits each engine's extra raises (`MIN % -1`, `<<` of a negative number)
without new options.

### D3. Behaviours outside the YAML

An option's core set is the YAML's values and the behaviours the engine
facts record, each extra one tagged with its fact. Every engine profile then
refines the core by construction, and the facts say why each extra is there.

Each such gap, where Substrait could state the behaviour (an option, an
option's value, a default) and does not, is also an entry of the upstream
ledger with `kind: "spec-gap"` ([docs/upstream/README.md](upstream/README.md)).
This design pass found seven, each checked against Substrait's `main` at
`a4d8e00`:

| Entry | The gap | Options here |
|---|---|---|
| [ST-1](upstream/bugs/ST-1.json) | a shift by a count outside the width, bits shifted out | `shift_range` |
| [ST-2](upstream/bugs/ST-2.json) | whether `atan2(0, 0)` is a domain error | `on_domain_error` |
| [ST-3](upstream/bugs/ST-3.json) | `corr`, `variance`, `std_dev` of one pair, a constant side, or non-finite values | `stat_degenerate` |
| [ST-4](upstream/bugs/ST-4.json) | NaN and `-0.0` in equality, grouping and sorting | `nan_equality`, `nan_order`, `zero_sign`, `nan_kind` |
| [ST-5](upstream/bugs/ST-5.json) | `inf - inf` and `0 * inf` in `add`, `subtract`, `multiply` | `nan_creation` |
| [ST-6](upstream/bugs/ST-6.json) | how a cast to an integer rounds; `FAILURE_BEHAVIOR_UNSPECIFIED` | `float_to_int`, `cast_failure` |
| [ST-7](upstream/bugs/ST-7.json) | what `SORT_DIRECTION_UNSPECIFIED` means | `null_order` (D6) |
| [ST-9](upstream/bugs/ST-9.json) | a result of finite doubles beyond the largest double: `±inf` or an error | double overflow to `±∞` (#575) |
| [ST-10](upstream/bugs/ST-10.json) | `upper`, `lower` with `char_set: UTF8`: Unicode's simple or full case mapping | `char_set` |
| [ST-11](upstream/bugs/ST-11.json) | integer `power` with a negative exponent | none: the reference raises (`Issue.negExponent`), D2 |
| [ST-16](upstream/bugs/ST-16.json) | a logarithm of zero that is NULL (Spark's), which `on_log_zero` cannot state | `on_log_zero` |

`CLUSTERED` needs no entry: Substrait's `relations/basics.md` defines it.

### D4. NaN payloads

A NaN is one of two codes, by its sign. No function sverify models reads a
payload, and `signbit` reads the sign
([duckdb-signbit](../engines/duckdb/facts/duckdb-signbit.json)).
WebAssembly treats a NaN's sign as a choice too, and IEEE 754 only
recommends that payloads propagate ([Prior work](prior-work.md#loose-specifications-and-profiles)).

### D5. Rounding of doubles where the plan omits it

The core leaves the YAML's five modes open, and the reference and every
engine profile fix `TIE_TO_EVEN`. This is what Substrait says, and #85's
error bounds become theorems of the profiles that fix the mode.

### D6. Sort keys without a NULL order

The core reads a key's `UNSPECIFIED` direction as `null_order` open, and
`CLUSTERED` as an order relation of its own: rows with equal keys adjacent,
the groups in any order. `Profile.substrait` accepts both, and the reference
and each engine profile fix the NULL order (DuckDB: `NULLS_LAST`,
[F2](../engines/duckdb/facts/duckdb-F2.json)). Substrait's sort
directions include both, so a faithful profile has to read them. The parser
keeps refusing them until step 1c lands the choice point and the relation.

Amended (2026-11-07): step 1c landed, and the parser reads both in a sort
relation's keys: an `UNSPECIFIED` or missing direction leaves the NULL order
open, which the reference fixes as NULLs last (D8), and `CLUSTERED` is its
own order relation. A window's or a measure's key must state its direction
(`parseSortKey`).

### D7. Per-plan checks

Translators are proved once, entry by entry, as the lowering and the lift are
today, and single plans are checked only for translations sverify does not
own (another producer's plan, an engine's own SQL). No plan pays for a proof
at run time, and the generated tables already carry the proofs.

### D8. The reference's NULL order

Where a key's direction is `UNSPECIFIED`, the reference puts NULLs last in
both directions: DuckDB's default ([F2](../engines/duckdb/facts/duckdb-F2.json))
and the default of the model's `SortKey` for hand-built values.

### D9. One tool per option

Each option gets one of three tools in the reference ([D21](#d21-tighten-the-reference-where-it-stays-practical)): raise, choose a value,
or leave it open. One table, a row per option, records the tool, the
precondition it creates, and the shim count per engine. The reference raises
only where that precondition is usually provable from the bounds or cheap to
check on the data; otherwise it chooses a value or leaves the option open.
Each strict choice creates a precondition for every plan that meets it, so
the table makes that cost visible next to the shims it saves
([What a proof under the reference guarantees](core-semantics.md#what-a-proof-under-the-reference-guarantees)).

### D10. Determinism

Whether a plan's result is determined up to row order is reported by
default, and required where the output's consumer states it needs it:
incremental refreshes and idempotent sink epochs. Those consumers state
their own observation, `q_det`, separate from the postcondition's
([D20](#d20-two-observations-per-output)); elsewhere the report names the
open choice.

Amended 2026-11-18 by [D48](#d48-a-result-is-determined-up-to-the-classes-its-observation-reads):
"determined" is up to row order and the member of each class of doubles, and
an observation that reads the members asks for the exact level.

### D11. Postconditions name the equivalence

Each output can carry a postcondition that names the equivalence its
consumer expects: rows as a multiset (the default) or as a sequence; floats
within the plan's bound `ε` (`floats="plan"`, the default, #689; computed from
the bounds `float-bounds/` proves over the reals),
exact, or within a stated tolerance, absolute, relative or in ulps, which
`verify` checks against `ε` on each engine; timestamps up to a precision;
strings up to NFC. Verification then
means that every engine result the route allows is equivalent, under the
stated relation, to a result the reference allows. A tolerance means "proved
within the stated tolerance", with #568's propagation of `ε` checking that
the tolerance holds; it is no verdict of its own. The user states what they
need, so the classes of [Classes of an engine's functions](core-semantics.md#classes-of-an-engines-functions)
become one question: does the route meet the stated relation.

### D12. Contracts and the observation

The same postconditions settle whether a contract can tell `q`-equal
results apart. The user states the observation `q`, and each other
`ensures` is either checked on the canonical representative (`q`'s
canonical map: sort the rows, `canon` the floats, truncate, normalise) or
falls in a syntactic class invariant under `q` (uniqueness, references,
bounds, aggregates for the multiset). Otherwise the checker reports which
`ensures` depends on what `q` ignores.

### D13. Choosing the route

`verify` and `run` choose the route by default: native under the engine's
profile, then translated from the reference (`translated`), then by the option-wise transfer check
([Which plans run on an engine](core-semantics.md#which-plans-run-on-an-engine)). The result
names the route taken. `semantics=` and an explicit route override the
choice. The default keeps a plan that verifies somewhere running without the
user knowing the profiles; the override keeps the choice inspectable.

Amended (2026-11-07): a fourth route, `recheck`, added in
[#586](https://github.com/AlexanderNenninger/sverify/pull/586), comes
after the transfer check: the checker proves the contract again under the
engine's profile (`python/src/sverify/routes.py`).

Each route ends in `Engine.contract_sound` (#900): the contract holds on the
rows the engine's model computes for the translated plan, under the engine's side condition (`Engine.NoRaiseSide` for DuckDB, `Engine.GuardFreeSide` for Polars and Spark, none for the reference).
The engine's actual output rests on `Engine.Runs` and the transfer check
(`Engine.contract_sound_runs`). Which options it fails on, engine by engine,
is [the realizability table](realizability.md) ([#900](https://github.com/AlexanderNenninger/sverify/issues/900)).

### D14. Engine versions

An engine profile is tied to the engine's versions: it records the version,
or range, its facts were probed at. A run on another version warns, and a
run on another major version is refused until the probes are re-run. A new
version that changes a fact gets a new fact with `supersedes` (the `engine-fact`
skill) and a new row in the profile. Facts hold for the version they
were probed at, and the profile is only as good as its facts.

Amended 2026-11-20 by [D70](#d70-engine-versions-probed-in-range-out-of-range):
the range is the minor releases that hold a probed version, an unprobed version
inside it warns, and one outside it is refused.

### D15. Where the observations live

The choices table holds, next to each choice, its class, its observation
`q` and its shim: each (profile, group, option) row reads choice, class,
`q`, shim, so an engine's realizability row comes from one table. This
extends step 1a's `ProfileTable` (#578, `core/Sverify/Core/Options.lean`): a
column for the class and `q`, one for the run-to-run variation
([D20](#d20-two-observations-per-output)) and one for the shim, filled for
engines in step 3a, and read by step 1c.

### D16. Engine correctness

An engine runs a plan correctly when it returns a result the reference
allows, or raises only where the reference may raise. Resource errors, such
as running out of memory, are excluded. The guarantee of no error
([What a proof under the reference guarantees](core-semantics.md#what-a-proof-under-the-reference-guarantees))
needs this stricter definition: under partial correctness, an engine could
raise anywhere and still be correct. Partial correctness is what
`Rel.duckdb_shim_sound` proves today for every lowered plan; for a plan
proved to never raise the two agree (`Rel.duckdb_sound`).

Amended (2026-11-08): `Engine.contract_sound` (`engines/Sverify/Engines/Sound.lean`,
[#900](https://github.com/AlexanderNenninger/sverify/issues/900)) proves
a proved contract on the rows each engine's model computes for the
translated plan, under the engine's side condition (`Engine.NoRaiseSide` for DuckDB, `Engine.GuardFreeSide` for Polars and Spark, none for the reference), through each engine's `Engine.Sound`. That the engine's actual
result is one its table allows stays trusted, as `Engine.Runs`, resting on the
tested rows `Engine.Refines` lists ([What is trusted](proofs.md#what-is-trusted)).

Amended (2026-11-17): that the translated plan does not raise is DuckDB's side
condition (`Engine.NoRaiseSide`), since DuckDB's model is its profile's
functions where they do not raise (`okImpl`). `Engine.Sound` and
`Engine.contract_sound` no longer take it: Polars and Spark hold under
`Engine.GuardFreeSide` and the reference under no condition
([#1484](https://github.com/AlexanderNenninger/sverify/issues/1484),
finding 13). A run that raises returns no result, and `Engine.Runs` speaks of
a result, so the guarantee to a user is the same.

Amended (2026-12-05) by [D77](#d77-what-an-engine-runs-and-what-its-soundness-states):
an engine's soundness has a second branch, stated of the plan the engine runs.

### D17. Changing the reference

While sverify is on 0.x, the reference changes where the design needs it. A
change to the reference ships in a minor version bump, with a
`docs/changelog.d/` fragment that says what changed. Bumping the minor version
costs little, and the fragment tells users which proofs may change.

Amended 2026-11-18 (approved by the maintainer): from 1.0 a change to the
reference is one of two kinds. An opening only makes more plans proved or
run: a raise becomes a value, an allowed set grows, a refusal is accepted.
It ships in a minor version. A changed value, a new raise or a narrower
allowed set ships in a major version. Each has a `docs/changelog.d/` fragment that
names the decision.

Why: a plan proved under one minor version stays proved, with the same
values, under the next.

### D18. Observations ordered by refinement

An observation `q'` refines `q` when `q'` observes everything `q` observes:
`q` factors through `q'` (`q = f ∘ q'` for some `f`), or equivalently
`ker q' ⊆ ker q`. Equality up to `q'` then implies equality up to `q`, so
the finer guarantee refines the coarser one, as `Allowed_P' ⊆ Allowed_P`
does for profiles. The identity is the finest observation, a constant the
coarsest. In Lean, equality up to `q` is `Relation.Equiv q`
(`core/Sverify/Core/ObsEquiv.lean`), and `Relation.Equiv_mono` proves that
`Obs.le q' q` gives it: equality up to `q'` implies equality up to `q`. Five
consequences:

1. The check. An engine function equal to the reference's up to `q_E`
   meets a postcondition that asks for `q_post` ([D11](#d11-postconditions-name-the-equivalence))
   exactly when `q_E` refines `q_post`. Otherwise a canonicalising shim
   makes the function's `q` finer, or the call is refused.
2. Components. `q` is a product of components (rows, floats, zeros and
   NaNs, timestamps, strings, errors), each a short chain from exact to
   coarse. Refinement is componentwise, so it is a partial order: rows as a
   multiset and strings up to case folding are incomparable.
3. Through a plan. Each operation keeps a component or coarsens it (a
   `LIMIT` without `ORDER BY` coarsens the multiset of rows), and the plan's
   output `q` must refine the postcondition's.
4. Tolerances join the floats chain: a tolerance `ε' ≤ ε` refines `ε`, with
   exact equality at the top.
5. The finest `q` is computable. The valid observations of a function, those
   with `q ∘ f_E = q ∘ f_reference`, are closed under meet (if two
   observations each agree on both functions, the pair of them does), so
   within the library of components there is one finest valid `q`. Sverify
   finds it per component by trying candidates from fine to coarse: probes
   give counterexamples that rule candidates out cheaply, and the finest
   candidate left is confirmed by a Lean proof against the engine's
   modelled behaviour (the search-and-prove machinery of the lowering
   search, `engines/Sverify/Engines/LoweringSearch.lean`), or by fuzzing where the
   engine is not modelled.

This makes D11 and D12 one comparison: the route's `q`, carried through the
plan, against the `q` the postcondition names. The finest valid `q` is the
`q` column of the choices table ([D15](#d15-where-the-observations-live)).

### D19. `AND` and `OR` raise eagerly

Amended by [D50](#d50-the-frontends-lift-and-and-or-so-a-guard-protects-the-next-operand):
the core stays eager, and the frontends lift an `AND` or `OR` over a raising
operand so a guard protects it.

An error in either operand of `AND` or `OR` may raise, whatever the other
operand's value (#604). `p AND q` is not a guard for `q`: in
`x <> 0 AND 10 // x > 1`, the division may run on the rows where `x = 0`.
The reference has always evaluated both operands (`Expr.issues` of `.bin`,
`analysis/Sverify/Analysis/Safety.lean`); D19 states it as a decision.

- It is what the engines do. DuckDB evaluates `AND` and `OR` as values,
  both operands first
  (fact `duckdb-exec-short-circuit`, #602),
  and Polars evaluates every operand and every `when`/`then` branch
  (fact `polars-exec-when-eager`, #603).
  An eager reference needs no shim on either.
- It is strict. A plan that relies on the short-circuit is not proved; the
  report says the operation sits inside an `AND` or `OR` and suggests the
  fix: guard the operation itself with a `CASE` whose value is not
  boolean, `(CASE WHEN x <> 0 THEN 10 // x END) > 1`, or state the guard
  as a precondition. A boolean `CASE` is evaluated whole, as `AND` and `OR`
  are, since an optimizer may rewrite it into them (`Parse.eagerly`).
- A non-boolean `CASE` stays lazy: DuckDB's is, and the Polars translation
  guards each branch's inputs where Polars computes every branch.

A filter above a join is analysed on the cross product of the join's loose
inputs (`Rel.loose`), so DuckDB pushing a raising `WHERE` into one side of an
inner or left join
(fact `duckdb-exec-filter-pushdown`, #602)
evaluates it on rows the analysis covers. A join whose other side is empty
has no pairs, while DuckDB still evaluates the pushed filter on the side's
rows. `Rel.HasIssueAll` models that case too (#1484 R3): each subexpression a
condition always evaluates may run on the rows of the join inputs it reads,
the other inputs' columns NULL (`Rel.ViewAllowed`), and
`Rel.mayIssues_sound_all` proves that `Rel.mayIssues` reports it.

DuckDB 2.0.0 also evaluates a `CASE`'s constant `WHEN` conditions when it
plans the query, with the evaluator that raises:
`SELECT CASE WHEN x > 0 THEN 1 WHEN 1 // 0 = 1 THEN 2 END FROM t` raises on
an empty `t`, and on a `t` whose rows all take the first branch (probed;
a constant `THEN` or `ELSE` that raises, `ELSE 1 // 0`, and a constant
`WHERE 1 // 0 = 1` on an empty table do not). A constant subexpression of a
condition that raises therefore raises whatever the data. The reference's
`CASE` evaluates a condition only on the rows that reach it, so a plan with
such a constant was proved and raised on DuckDB
([#609](https://github.com/AlexanderNenninger/sverify/issues/609)).
Under D21 the reference now counts every constant subexpression that raises
as raising for the whole plan, whatever the data and whichever branch a row
takes (`Rel.constIssues` in `analysis/Sverify/Analysis/Safety.lean`): stricter than
DuckDB, which leaves a constant `ELSE` or `WHERE` alone, and constants that
raise are rare in real queries. No precondition rules one out; the report
names the constant.

Note (2026-11-19, theory advisor): D19 states the reference's raise set. An
engine may evaluate a conjunct on fewer pairs: a pair that another conjunct
makes not TRUE is in no allowed result (`isTrue_and3`), so by D16 the engine
may return there. Polars's hash-join keys do, and DuckDB's joins do. No
reference value, allowed set or raise set changes.


### D20. Two observations per output

Each output has two observations, checked independently.

- `q_post`, for correctness, is stated by the postcondition
  (`sv.equivalent`, [D11](#d11-postconditions-name-the-equivalence)), by
  default the multiset of rows with doubles within the plan's `ε` and other
  values exact. Every engine result must
  equal, up to `q_post`, some result the reference allows. The check is
  D18's: the class `q` of each engine row must refine `q_post`.
- `q_det`, for reproducibility, is stated by whoever consumes the output.
  An idempotent sink or an incremental refresh declares its own: a sink
  that overwrites partitions may tolerate `ε`, one that compares checksums
  needs exact bits. A plain run declares none, so determinism is only
  reported ([D10](#d10-determinism)). The check: the engine's run-to-run
  variation, carried through the plan as D18 carries `q`, must refine
  `q_det`. `q_det` also chooses the level of determinism: one that reads the
  members of a class asks for the exact level
  ([D48](#d48-a-result-is-determined-up-to-the-classes-its-observation-reads)).

The two are independent, and `q_det` is often the finer one. Polars's
streaming float `SUM` varies in the last bits between runs, and grouped
float sums vary between runs on both of Polars's engines (the
characterization pipeline's probes), so such a plan passes a sink whose
`q_det` allows `ε` and fails one that needs exact bits, with the same
`q_post`. A `LIMIT` without `ORDER BY` can be correct under a multiset
`q_post` and still fail every `q_det`, since which rows it keeps can change
between runs.


### D21. Tighten the reference where it stays practical

Sverify tightens the reference when that costs little in practicality. Where
an engine differs from the reference on an edge case, the reference raises
there, and the engine needs no shim, as long as the precondition that
excludes the edge case rarely bites real queries: it is proved from the
bounds or checked on the data by a guard. A guard costs a check where the
precondition is not proved; a shim costs a rewrite on every run. D9's table
records the tool for each option. This is how D9 chooses between raising and
choosing a value.

Example: `power(-∞, y)` for a non-integer `y` raises in the reference.
IEEE 754 gives `+∞`, and Polars's `** 0.5` gives NaN through `sqrt`, so
Polars needs a guard for such plans and no shim.

Note 2026-11-18: [D47](#d47-raise-value-or-open-where-engines-differ) states
when the reference raises. The `power(-∞, y)` example is a domain raise under
its rule 2: a negative base with a non-integer exponent is outside the real
power function's domain, whatever the base's size.

A second example: a constant subexpression that raises (`1 // 0 = 1`)
counts as raising for the whole plan (#609, under D19), since DuckDB may
evaluate it when it plans the query.

Note 2026-11-29 (rulings 100 and 303): Polars has the same reason. It
evaluates a branch whose inputs are only literals on every row, and under
`group_by().agg` and `over()` every branch
([polars-exec-when-eager](../engines/polars/facts/polars-exec-when-eager.json)).

### D22. Four route classes, and tolerances are observations

A route's class is one of four: `exact` (every result the engine gives is one
the reference allows), `observed` (equal to such a result under an
observation the postcondition states), `shim` (either of those after the
translation's shim) and `refused`. The classes `refines`, `refines` up to an
observation and `approx` of [Classes of an engine's functions](core-semantics.md#classes-of-an-engines-functions)
map to `exact`, `observed` and `observed`. User-facing docs say
"observation", or "observation model" in prose, and never `q`.

Why: a tolerance is an observation of doubles. `sv.within` is already a
component of `sv.equivalent` (`floats=sv.within(...)`), ordered by
refinement with the other components (D18, item 4). Tolerances differ from
the other observations only in how they compose, by adding their `ε`, and
the checker's propagation of `ε` through a plan handles that. A separate
`approx` class told the user nothing the observation did not.

### D23. Inferred preconditions are errors by default

A precondition sverify infers to rule out a runtime error (`total // qty`
needs `qty != 0`, `amount * 2` needs `amount < 2**62`) is a checking error by
default: `verify` reports the plan as not proved and names the precondition,
where it came from, and the fixes, which are to declare it in `requires` or
to rewrite the plan so no row needs it (filter those rows first, or a `CASE`).
`on_inferred=` chooses: `"error"` (the default), `"warn"` (assumed, checked
on the data before each run, with a warning), `"ignore"` (assumed and
checked, as before #655) or `"off"` (nothing inferred or assumed: a `SUM`
that may overflow is an error too; `infer=False` before 0.6, #690).

Why: an assumed precondition is checked on each batch, and a batch that
breaks one is refused before the run (#604). An inferred precondition is
therefore a run-time error the user never asked for: a job that refuses
data because of a bound nobody wrote down. Declaring it puts the decision
with the user, and the declared form documents it.

Amended 2026-11-18 (theory advisor): a condition is inferred when it is a
condition on single rows of an input that the report prints as a `requires`
line: a non-zero divisor, a bound on an integer operand, an argument in a
function's domain. It is assumed when no single input row decides it: a `SUM`
fits 64 bits (it depends on the group's size), and an operation on doubles
stays finite (stating it on the inputs needs a bound on every double column).
Assumed conditions keep their checks on the data (`Report.assumed`,
`Issue.assumed`). An unmet inferred precondition gives the verdict
`unproved`, and a plan whose only open conditions are assumed gives
`proved_with_checks`.

<a id="d24-tie-order-belongs-to-the-deterministic-profile"></a>

### D24. Tie order is open, and determinism is proved

The reference leaves `tie_order` and `tie_pick` open. Rows that tie in an
`ORDER BY` or in a window's order come in any order, a `FETCH` takes the
first rows of any order the plan allows, and `FIRST`, `LAST`,
`ARG_MIN`/`ARG_MAX`, `STRING_AGG`, `collect` and `MODE` take the rows that
tie in their own order in any order. `Rel.OrderAllowed`
(`core/Sverify/Core/OrderAllowed.lean`) holds the results of every such order, and a
contract holds on all of them: `contract_sound_all` for postconditions,
`Rel.keys_sound_all` for keys. An engine's own pick is one of these orders,
so it runs natively.

`Rel.eval` computes one allowed order: a stable sort (`List.mergeSort`) and
rows in list order (`Rel.eval_orderAllowed`). Determinism is a property of a
plan, which the checker proves, and no profile states it: a plan is determined when every
result the reference allows is `Rel.eval`'s up to row order (`Rel.detPlan`). A
consumer that needs a rerun to give the same rows asks for it, through
`run(reproducible=sv.equivalent())` or a sink's `reproducible=`
([D10](#d10-determinism), [D20](#d20-two-observations-per-output)). Engines
read tables in an order of their own, so no shim reproduces list order on
them, and a plan whose order is total, by a tie-break key or a uniqueness
precondition, is the one that qualifies. A plan without one is refused for
that requirement, and the refusal names each place where ties stay open
(`str(report)`, with the keys that would close them in `Report.ties`).
Since [D48](#d48-a-result-is-determined-up-to-the-classes-its-observation-reads)
determinism has two levels: up to the member of each class of doubles
(`Rel.detClass`, `Report.deterministic`), and exact (`Rel.detPlan`).

An order-sensitive operator reads one sorted enumeration of its input, and
its meaning is the set over all of them (`Lin` and `Sem`,
`analysis/Sverify/Analysis/Seam.lean`, #928). Below an unordered operator, as with a
`FETCH` without a total `ORDER BY` under a join, the order is forgotten and
the result is a set of multisets (`Rel.Bags`): this is where the tie order's
nondeterminism lives. `verify` and `run` allow such a plan, and the proofs
hold for every member; `refresh` commits one member and refuses it unless
the plan has one (`Rel.bags_iff_perm_eval`, `Rel.bags_fetch_two`).

Why: `Rel.eval`'s one order leaked into four places
([#679](https://github.com/AlexanderNenninger/sverify/issues/679)).
Theorems about `FETCH`, ties and windows held for that order only. The
catalogue and the oracles compared each engine with it, and reported
legitimate picks as `tie_order` differences. Shims imitated
`List.mergeSort` on engines, and Polars refused or shimmed picks it could
run natively.

Amended 2026-11-18 (theory advisor): two refusals predate this decision and
go.

- Spark's writer refuses a `FETCH` and a window over ties unless the report
  is deterministic, because no Spark order "can stand for Lean's list order"
  (`engines/spark/src/sverify_spark/dialect.py`).
  Spark's own pick is one of the allowed orders, so the plan runs natively.
  Its rerun row for `tie_order` says what two runs agree on.
- The parser refuses `MODE` without an `ORDER BY`
  (`frontend/Sverify/Frontend/Parse.lean`). Without one every row
  ties, so any of the most frequent values is allowed (`tie_pick`), and the
  report names the place.

Each opens when its engine fact exists: Spark's tie behaviour for sorts,
`LIMIT` and windows, and each engine's `mode` returning one of the most
frequent values. Until then the refusal's message names the missing fact.

### D25. Float aggregates are correctly rounded exact sums

In the reference, a `SUM`, `AVG`, `VAR_*`, `STDDEV_*`, `COVAR_*` and `CORR`
of doubles is the correctly rounded value of the exact sum or moments. Every
finite double is an integer multiple of 2⁻¹⁰⁷⁴, so the sum of the values is
an exact dyadic rational; the result is the double nearest to it, ties to
even (`floatSumCR`, `core/Sverify/Core/FloatExact.lean`), and `AVG` is the exact
sum divided by the count, rounded once (`floatAvgCR`). NaN and infinities
follow IEEE 754: a NaN, or `+∞` with `-∞`, gives NaN, and one kind of
infinity gives it. The value is a function of the multiset of values, so it
is one value and order-free (`floatSumCR_perm`).

Engines add in an order of their own: DuckDB in the order values reach each
thread's state (`duckdb-sum-double`), Polars pairwise in blocks of 128
(`polars-sum-float-streaming`), Spark per partition (`spark-sum-double`). Each refines the reference up to the
plan's bound, the distance of any order of additions from the exact sum
(`StdModel.epsilon_sum` in [`float-bounds/`](float-bounds.md)) plus half an
ulp of the final rounding (`epsilon_sum_cr`). Their `sum_order` rows stay
`approxWithin "plan"`, so a double `SUM` or `AVG` on an engine is
`observed (tolerance)`, as it was. Their `agg.fsum` `rounding` rows are
`approxWithin "plan"` too, proved by the same theorem (#929): its standard
model holds of every rounding to nearest, whatever the tie rule, so the
engine's rounded additions stay within the plan's bound.

Three consequences:

- `sum_order` and `stat_algo` are no longer choices of the reference. They
  stay choices of the engines, and the reference's row is `EXACT`.
- `Rel.detPlan` is true of float aggregates, so `contract_sound_all` covers
  every result the reference allows for them.

  Amended (2026-11-07, #1017): this holds of closed plans (`Rel.closedB`); a
  plan with open measures goes through `contract_sound_allowed` and
  `Rel.FloatOpenSafe`. Amended 2026-11-19: no double `SUM` or `AVG` is an open
  measure after D25, so `Measure.openB` and the machinery for it are removed.
- A tolerance is a metric: bounds add along a pipeline
  (`Near ε₁ a b → Near ε₂ b c → Near (ε₁ + ε₂) a c`), and no tolerance passes
  through a filter, group key or sort on a double column.

Why: the reference added doubles one by one in list order (`floatSum`) and
allowed every order and grouping (`FloatSums`). The engines' results were
then the reference's only in DuckDB, which emulated Lean's order with
`list_reduce`; Spark and Snowflake refused double sums for want of a row
order; five facts about `floatSum` were axioms. The correctly rounded sum
turns them into theorems, lets every engine run `SUM` and `AVG` natively,
and gives incremental maintenance an exact state with no drift. A
postcondition at a rounding boundary can move by an ulp, which `sv.approx`
absorbs. The epic is
[#919](https://github.com/AlexanderNenninger/sverify/issues/919).
Precedents: Müller et al. ("Reproducible Floating-Point Aggregation in
RDBMSs", ICDE 2018, [arXiv:1802.09883](https://arxiv.org/abs/1802.09883)) make `SUM` order-free in a database; Neal's
superaccumulator ([arXiv:1505.05571](https://arxiv.org/abs/1505.05571))
computes the correctly rounded sum at less than twice the cost of a naive
one.

Note ([#1032](https://github.com/AlexanderNenninger/sverify/issues/1032)):
window aggregates of doubles take the same per-measure profile choice as
grouped aggregates; the reference is unchanged. An engine's window sum is
within the plan's bound where its window algorithm sums the frame's own
values (`window_sum_algo`: each frame anew, a tree, or a running sum).

### D26. Two equalities for NULL

In a predicate (`WHERE`, a join's `ON`, `IN`, a `CASE` condition)
`NULL = NULL` is unknown, so a NULL never matches, never equals and never
compares: three-valued logic, `and3`/`or3`, `UnFn.apply .not` and `BinFn.apply .eq` in
`core/Sverify/Core/Expr.lean`. In `GROUP BY`, `DISTINCT`, `UNION` (distinct),
`EXCEPT`, `INTERSECT`, a window's `PARTITION BY` and `IS NOT DISTINCT FROM`,
all NULLs are one value: syntactic equality, `Value.decEq` in
`core/Sverify/Core/Value.lean`, as `dedup` and `groupKey` use it. A key
(`sv.unique`, `KeyOn`) uses the second, so two rows with NULL in a key column
collide, which is stricter than SQL's `UNIQUE` (`Keys.lean`'s header). The
anti part of a left join and a semi or anti join use the first.

Nothing in the core changes. The decision names what it does, so that an
encoding of difference or provenance
([#905](https://github.com/AlexanderNenninger/sverify/issues/905))
keeps the two apart.

### D27. The size hypothesis is the only size assumption

`Rel.Small` (`analysis/Sverify/Analysis/Safety.lean`): every string has fewer than 2³²
characters, every relation a window reads fewer than 2⁶² rows, and every
relation an aggregate reads fewer than 2⁶³. It is a hypothesis of every
soundness theorem over windows and aggregates, never an axiom, and no other
size bound is assumed anywhere. [portable-semantics.md](portable-semantics.md)'s
"Overrides" table states it. A new theorem that needs another bound adds it
to `Rel.Small`, beside the others. Every list has fewer than 2⁶² elements
(`Text.listCap`, `core/Sverify/Core/Text.lean`,
[#5484](https://github.com/AlexanderNenninger/sverify/issues/5484)): the core
caps a list's length and a position in it there, as it caps a string's at
`Text.sizeCap`, so no theorem needs a hypothesis for it.

### D28. Lambdas have lexical scope

A lambda in a higher-order call (`Expr.hof`: `any_match`, `all_match`,
`transform`, `filter`) sees the enclosing row, as DuckDB's lambdas can read
outer columns (`list_transform(l, x -> x + col)`). Its body is evaluated on
`x :: row`: field 0 is the parameter and the row's column `i` is field
`i + 1`; a nested lambda's body reads its own parameter as 0, the outer
parameter as 1 and the row from 2 (de Bruijn order). #922's draft
numbered the row first; with the parameter first a body keeps its meaning
when columns are appended to the row, so `Expr.eval_append`, the lemma
behind every pushdown, holds of bodies unchanged, and a closed body (field 0
only) means what it meant before.

The parser reads Substrait's references this way (`Parse.openBody`:
`lambdaParameterReference` with `steps_out` `k` inside `k` nested lambdas,
`rootReference` one further per lambda) and the writer writes them back
(`Write.closeRefs`). Every function that renumbers a row's columns renumbers
a body under one binder (`liftIdx`, `liftPred`, `Expr.shift` with a cutoff,
`Expr.subst` with a shifted substitution), and the kind checker types a body
under its element's kind in front of the row's (`Expr.kindT`). Accepted plans
keep their meaning: before D28 the parser refused a body that read the row.

Why: a closed lambda cannot express `contains` of a column or a filter by an
outer value, and the review of the core (#893) found the restriction in
`Expr.eval`, `Expr.refsLt` and the parser, none of it needed by a proof.

### D29. A value has its kind

Decided 2026-11-07 (#923).

`Value` has a constructor per kind (#923): `int`, `float` (a double's code),
`date` (days), `ts` (microseconds, with or without a time zone), `tod`
(microseconds since midnight), `dec s m` (scale and unscaled integer) and
`struct`, beside `null`, `bool`, `str` and `list`. Intervals stay `int`. A
function of one kind gives NULL on another, so a double can no longer pass
for an integer or a timestamp for a date. Comparisons (`Value.numPair`) take
two numbers of one constructor, decimals of one scale: `=` is TRUE only of
equal values, which equi-joins rest on (`isTrue_eq`). The parser brings both
sides of a decimal comparison to their common scale (`UnFn.dkind`).

`SUM` (`sumOf`) gives a decimal of scale `s` when all its values are
decimals of scale `s`, and otherwise the integer sum of the integers and the
decimals' unscaled values, a mix of decimals with other values or with
other scales included. This case is unreachable for a plan the kind checker accepts; it binds no engine, and no contract theorem is stated for unchecked plans.
The checker is D28's (`Rel.kinds_sound`). The mixed value is a don't-care,
chosen to keep `SUM` independent of the order of its values (`sumOf_perm`)
and of how a partition splits them (`sum_partials`) without a side condition.
A NULL for a mix would break the second: a part that mixes kinds gives NULL,
the combining `SUM` skips NULL parts, and the parts left would add up to a
number where the whole gives NULL.

The abstract domain records the kind of a column's numbers (`AVal.nk`, with
`none` as top). A value of kind `k` is in an abstract value only if its `nk`
is `none` or `some k`, and the join of two different kinds is `none`. Static
kinds from the kind checker may refine `nk` on checked plans later.

Why: the kinds were in the parser and the kind checker (#924) only; with them
in the values, a well-kinded plan's values have their kinds by evaluation, and
the float facts state their premises about doubles. Those were the trusted
axioms `floatSum_mem`, `floatAvg_mem`, `floatSum_sign`, `floatSum_twoPhase`
and `floatAvg_twoPhase`; D25 retired them for theorems about the correctly
rounded sum (`floatSumCR_mem`, `floatAvgCR_mem`, `floatSumCR_sign`,
`twoPhaseSum_near`, `twoPhaseAvg_near`).

### D30. Statistical aggregates are correctly rounded exact moments

Decided 2026-11-07 (#918).

In the reference, `VAR_SAMP`, `VAR_POP`, `STDDEV_SAMP`, `STDDEV_POP`,
`COVAR_SAMP`, `COVAR_POP` and `CORR` of doubles are rounded once from the
exact moments of the values: the count `n`, and `Σx`, `Σx²` and `Σxy` as
exact dyadic rationals, since every finite double is a multiple of
2⁻¹⁰⁷⁴ (`FloatMoments.lean`). The co-moments `S = Σx² − (Σx)²/n` and
`C = Σxy − Σx·Σy/n` are exact. The variance is `S/d` rounded to the nearest
double, ties to even, with `d = n − 1` for a sample and `n` for the
population; the covariance is `C/d` rounded once. `STDDEV` and `CORR` are
rounded by comparing squares against the midpoint, with no square root
computed: `√(S/d)` and `|C|/√(Sxx·Syy)` against each candidate's midpoint
`m` by `m² · d < S` and `m² · Sxx · Syy < C²`, with `C`'s sign
(`sqrtMag`). Each is one value, a function of the multiset of values
(`varOf_perm`, `covOf_perm`, `corrOf_perm`), whatever the engine's
algorithm.

NULL as before D30: no values, a sample of one, and for `CORR` fewer than two
pairs or a side whose values are all equal, which is `Sxx = 0` or `Syy = 0`
(`stat_degenerate` `NULL`; `corrOf` gave NULL there before D30 too). NaN and
infinities as `varOf` had them: a NaN among the values gives NaN, and an
infinity gives NaN in `Rel.eval` and raises in a plan the checker accepts,
since its deviation `∞ − ∞` would create a NaN (#257; `nan_creation`'s scope
covers it, `AggFn.nanCase`). A finite result past
the largest double raises (#575).

Engines keep their own algorithms: Welford's update with Chan's merge in
DuckDB, Spark and grouped Polars, a blockwise two-pass in ungrouped Polars.
Each is within the plan's bound of the reference's value: the algorithm's
distance from the exact moments (`StatProps`, proved for Welford and Chan as
`StdModel.core_var_chan`, `core_cov_chan`, `core_corr_chan` in
`float-bounds/`), plus half an ulp of the reference's rounding. Their
`stat_algo` rows are `approxWithin "plan"`, as `sum_order`'s are, and
`StatAlgo` keeps `StatProps` as what `GENERIC` and `WELFORD_CHAN` allow. The
writers clamp an engine's variance and deviation at `0` and its correlation
to `[-1, 1]`, NaN kept (`Dialect.clamp_stat`, Polars likewise): the exact
value lies in the interval, so clamping never moves the engine's value
further from it (`Stat.clamp_near`), and `var ≥ 0` and `|corr| ≤ 1`
hold of every engine's result. The bounds differ in kind: `VAR_*` and
`STDDEV_*` are relative to the spread, the deviation's half the variance's;
`CORR`'s is absolute, about `c · n · u`; `COVAR`'s is absolute, scaled by
`√(Sxx · Syy)`, or relative only under a sign-definite precondition.
`Report.epsilon` (since 1.0 the bound `report.lenses` prints) reports `VAR_*`, `STDDEV_*` and `COVAR_*` columns
(`Epsilon.statEps`). `CORR` has no data-free bound (decided 2026-11-08,
#918): its distance to the reference is bounded only under a lower bound on
both sides' variances (`core_corr_chan`'s `L`), stated by the user and
checked by the run as a precondition, never inferred. Without one, a `CORR`
postcondition beyond `[-1, 1]` and the clamp is tested only, and the report
names that precondition as the way to a bound (`Epsilon.corrWhy`). The
contract language has no preconditions on aggregates yet, so the stated
bound waits for them. Snowflake keeps
refusing these aggregates (Snowflake behaviour recorded privately).

Consequences:

- `stat_algo` is no longer a choice of the reference; it stays a choice of
  the engines, and the reference's row is `EXACT`.
- The statistical aggregates are order-free (`AggFn.orderFree`), so
  `Measure.closedB`, `Rel.closedB` and `Rel.detPlan` hold of plans with them,
  and `contract_sound_all` and `contract_sound_allowed_closed` cover them.
  `QUANTILE_CONT` stays the only open measure.
- `varOf_props`, `covOf_props` and `corrOf_props` are retired, and
  `Rel.eval_allowed` rests on Lean's standard axioms alone.
- A postcondition at a rounding boundary can move by an ulp, which
  `sv.approx` absorbs.

Note (2026-11-16, #1486; no new decision): `StatProps`, the model of
`GENERIC` and `WELFORD_CHAN`, asked for the reference's own value outside
`Stat.fits` (more than 2³² values, or one above 2³⁹⁸ in magnitude). For
finite values that is false: `var_pop([1e150, 3e150])` is
`1.0000000000000002e+300` exactly rounded and `9.999999999999999e+299` on
DuckDB 2.0.0 and on streaming Polars 2.1.0. The last branch of `varStat`,
`covStat` and `corrStat` now splits in three: a NaN or an infinity among the
values gives the reference's value (`nan_through`, the infinity raise and
`Stat.nanGuard_varStat` rely on it); finite values inside `Stat.fits` give
the properties; finite values outside it are open, any double. No verdict
changes: such a column has no plan bound (`doubleMag`, `statEps`) and the
route reports it unproved. The reference's value and its promises are
unchanged.

Why: before D30 the reference stated generic properties for these
aggregates and let engine profiles refine them, so a plan reading one left
the engine a choice of value. `Rel.FloatOpenSafe`, `contract_sound_allowed`'s
side condition, failed for any such plan: `SELECT VAR_POP(x)` allowed many
values while an order fixed one. Exact moments give one value with no
algorithm imposed on engines, as D25 did for sums, retire three axioms, and
are the state an exact incremental `VAR` needs (#918 Part B). The cost:
engines go from refining exactly to within a plan's bound.

### D31. Double arithmetic is exact, rounded once

Decided 2026-11-07 (#929).

The reference defines +, −, × and ÷ of doubles as the exact result rounded
once to binary64, to nearest, ties to even, with IEEE 754's rules for
infinities, NaN and the sign of zero: an exact zero from non-zero operands
is +0, products and quotients take the XOR of the signs, a non-zero result
that rounds to zero keeps its sign. The sign of a NaN an operation produces
is open; an engine fact may pin it per platform. `pow`, the libm functions
and casts to double are separate decisions. On an IEEE engine no finite
value changes; the eight float axioms become theorems. Each engine carries
one fact per platform, binary64 with round to nearest even, no contraction,
no flush to zero, checked by a differential probe; an engine without it gets
a shim or a refusal.

The reference observes these results through its own zero and NaN rules
(ONE_ZERO, #89; `on_division_by_zero`); a profile with IEEE `zero_sign` sees
the signed result. (Corrected 2026-11-09: see below.)

In the model (`core/Sverify/Core/FloatArith.lean`): every finite double is an
integer multiple of 2⁻¹⁰⁷⁴, so the exact sum, difference and product are
integers in that unit, the product in 2⁻²¹⁴⁸, and the quotient a fraction of
two. `ofExactDiv` rounds each, as it rounds D25's sums, to the nearest
multiple of `ulp = 2^max(e−52, −1074)` with ties by that multiple's parity,
and to `±∞` at `|q| ≥ 2¹⁰²⁴ · (1 − 2⁻⁵⁴)`. `addI`, `subI`, `mulI` and `divI` are
IEEE 754's operations on every code, `-0.0` and the negative NaN included.
The reference's `fadd`, `fsub`, `fmul` and `fdiv` are these operations on the
raw values, and on finite operands they are the rounded exact result up to the
sign of a zero (`fadd_fin` …, stated on `canon` of the result).

Consequences:

- `FloatCode.add_scaled`, `sub_scaled`, `mul_scaled`, `div_scaled`,
  `div_scaled_err`, `add_nonneg`, `mul_nonneg` and `div_nonneg` are theorems
  (#582's axioms). `FloatCode.exp_fin` (libm's `exp`) stays an axiom.
- `Expr.eval`'s `+ − × ÷`, the double sums and ratios of `Aggregate`,
  `Window`, `Profile`, `DuckDBSQL`, `AllowedP` and `AllowedNear`, and the
  interpolation of `QUANTILE_CONT`'s value use them; `contAllowed`'s interval
  stays, so the quantile's formula stays open. `pow` and `log` keep native
  doubles (`lift₂`).
- `FloatArithCheck.lean` checks the operations against native doubles bit
  for bit, signed zeros included, on edge values, ties and pseudo-random
  operands at every exponent; and the reference's against `lift₂`, which they
  replace.
- The checker computes with integers where it called the FPU, and no
  `@[implemented_by]` hides the IEEE assumption in its runtime.

Why: native `Float` is opaque to the kernel, so no rounding bound on `x + y`
or `x · y` was provable, and the checker trusted eight axioms for them. The
exact definitions make `Rel.eval` on doubles unfold in proofs, which the
tolerance fold of #929 needs for its arithmetic rows (`c · x`, `x ± y`,
`x · y`, `x / y`). The trust moves to each engine's fact.

Correction, 2026-11-09 (approved by the maintainer, via the theory advisor):
"The reference is IEEE on the full float code set, signed zeros and signed
NaNs included; `canon` applies only at identity boundaries; the reference
raises or leaves the result open where engines disagree."

- Values stay raw. A read gives the stored double, and every scalar function
  of doubles, arithmetic, negation, `%`, rounding and the libm functions,
  runs on the raw value and gives IEEE's result, `-0.0` included:
  `0.0 * -1.0` is `-0.0`, `-(0.0)` is `-0.0`, `sqrt(-0.0)` is `-0.0`,
  `-4.0 % 2.0` is `-0.0`, `atan2(-0.0, -1.0)` is `-π`. There is no `canon`
  after a scalar operation. A NaN an operation produces is the NaN code (its
  sign stays open, as above).
- Under `zero_sign` = `ONE_ZERO` and `nan_kind` = `ONE_NAN`, `canon` applies
  at the identity boundaries: `=` and `<` (lists and structs element by
  element), and the keys of `DISTINCT`, `GROUP BY`, joins and window
  partitions. `-0.0 = 0.0` and `-NaN = NaN` are true. A profile with IEEE
  zeros applies it nowhere.
- Where the engines agree on `-0.0`, the reference gives their value:
  `CAST(-0.0 AS BIGINT)` and `CAST(-0.0 AS DECIMAL)` are `0`, `sqrt(-0.0)` is
  `-0.0`, `-0.0` is finite. Domains read one zero: `ln(-0.0)` raises as
  `ln(0.0)` does, `atan2(-0.0, 0.0)` as `atan2(0.0, 0.0)`. Where they
  disagree, the reference raises: `x / -0.0` and `x % -0.0` raise as
  `x / 0.0` does (DuckDB gives `-∞`, Spark under ANSI raises).
- In the model: `FloatCode.ofFloat` and `toFloat` keep `-0.0` (`ofParts`),
  `fmod` gives a zero the dividend's sign, casts and `FMath.inDomain` read
  `canon c`, `fneg` is `negI`. The contract analysis bounds a double by its
  canonical code (`NumKind.norm`); a function's soundness holds up to `canon`
  (`Value.CanonEq`), and the functions of native doubles, whose abstractions
  bound nothing, by their shape alone (`Value.ShapeEq`, `mapAbs_top_sound`).
- `ORDER BY` is an identity boundary too: it sorts by a total preorder on
  canonical values, and rows tied on it may come in any order (`Allowed`).
- Where a class has several members, a `DISTINCT` row, a `GROUP BY` key and
  a `MIN` or `MAX` in a group or a window frame may be any member of the
  class present in the input, or the class's canonical value (`IsReps`,
  `AggFn.Picks`, `WinFn.Allowed`; `QUANTILE_DISC` and `MODE` too since D45). Spark and DuckDB
  emit the canonical value, so a group of `-0.0`s comes out as `+0.0`;
  Polars emits a present member. `Rel.eval` keeps one admitted value, the
  raw-least member. Where the keys and arguments hold no doubles, each class
  has one member and the output is unique (`aggAllowed_eq`, `Rel.detPlan`'s
  `noDoubles` guards, which belong to the exact level since
  [D48](#d48-a-result-is-determined-up-to-the-classes-its-observation-reads)). A whole condition can tell the members apart
  (`atan2`), so a `DISTINCT` keeps the facts with one value on a class: the
  comparisons of numbers, and conditions `Expr.canonSafe` admits
  (`Fact.classSafe`).
- Incremental maintenance keeps its state per class and emits the class's
  canonical key: the maintained output of `GROUP BY` and `DISTINCT` is one
  the reference allows (`LinearAgg.aggregate_maintained`,
  `distinct_maintained`, `ExtremeAgg.extreme_maintained`).

Why: the reference must compute what the engines compute on a stored or
computed `-0.0`. Canonicalising reads or results instead is unsound: `atan2`
tells the zeros apart, and a `-0.0` made mid-plan (`0.0 * -1.0`) escapes a
canonicalising read. The engines normalise exactly at the identity
boundaries (Spark's `NormalizeFloatingNumbers`, DuckDB's hashing, Polars's
grouping; their facts).

Note (2026-11-15): the writers still applied the earlier rule, canon on every read and scalar result, so the written plan gave `atan2((0.0 * -1.0) + 0.0, -1.0) = π` where the reference gives `-π` (#1461). The writers print raw values and canon a key only where an engine's fact says its boundary tells the zeros apart. No reference value or allowed set changes.

Note (2026-11-09, theory advisor): a zero in an option's scope is either zero
(`Value.hasZero` reads `FloatCode.isZeroCode`), so `zero_sign`'s scope holds
a `-0.0` argument or result too, and `fp.elem` takes `zero_sign` for `atan2`
(Spark's reads `-0.0` as `0.0`). No reference value or allowed set changes.

Amendment, 2026-11-21 (ruling 248, #271): the reference's doubles are
values of binary64. Every integer magnitude up to the largest has a code, but
only those with at most 53 significant bits are doubles (`FloatFormat.Dbl`).
On a catalog of doubles, with doubles for the plan's constants, every double
the reference computes is one (`Rel.eval_dbl`, `core/Sverify/Core/EvalDbl.lean`):
rounding gives 53 bits (`FloatCode.dbl_ofExactDiv`), the arithmetic above needs
no hypothesis, and `floor`, `ceil`, `round` and `fmod` keep doubles
(`core/Sverify/Core/FloatDbl.lean`). The casts of integers and decimals state it
of their results (`IntConv.dbl`, `DecToDouble.dbl`). No result changes. A
lowering entry may rely on it where the engine's function differs from the
reference's only on codes that are no doubles (Spark's `floor` and `ceil`).

Amended 2026-11-29 by the maintainer (ruling 300): the correction's "values stay raw, a scalar operation gives IEEE's result" is `Rel.eval`'s rule, not a promise. The promise is the class ([D47](#d47-raise-value-or-open-where-engines-differ)'s rule 1, as amended). Canon at identity boundaries is unchanged.


### D32. Calendar functions work on the reference's timestamps, 0001 to 9999

Amended 2026-12-14 ([D82](#d82-a-computed-timestamp-keeps-clear-of-the-ends-of-64-bits)): "A DATE or
TIMESTAMP value of the reference lies in 0001–9999 by its type" below holds of a value a plan
reads. A computed timestamp may leave those years: moved by an interval or by a count of
microseconds it is the sum, and its cast to a date is that sum's day. A date moved by days or
months still raises outside the range (#251), and every calendar function raises on an operand
or a result outside it. A plan's output may therefore hold a DATE or TIMESTAMP outside
0001–9999, which the next read refuses. Recomputes sinks: no.

Decided 2026-11-08 (signed off by the maintainer, reviewed by the theory
advisor).

The reference's timestamps are those of its dates (#251): 0001-01-01
00:00:00 to 9999-12-31 23:59:59.999999, `Time.tsMin` to `Time.tsMax` in
microseconds since 1970. Every calendar function is defined on all of them,
with the proleptic Gregorian calendar of `core/Sverify/Core/Time.lean`.
`date_part`, `strftime`, `time_of_day`, adding months to a timestamp,
truncation to a week, month, quarter or year, truncation of a date, and
`date_bin` raise (`Issue.overflow`) where the operand or the result leaves
the range. They no longer depend on a ±2⁶³ nanosecond range (1677 to 2262)
or on chrono's ±262,142 years. 0001-01-01 is a Monday, so no
truncation of a timestamp in range leaves it. A `date_bin` origin outside
the range is refused when the plan is checked, never at run time.

A DATE or TIMESTAMP value of the reference lies in 0001–9999 by its type. A
source value outside it fails the read, named; a computed date outside it
raises (#251). Calendar functions are total on the reference's values
(`Value.InCalendar`, `UnFn.datePart_issue_of_inCalendar`): a column read
needs no guard and no inferred precondition, and only a computed argument
can leave the range. The read checks each DATE and TIMESTAMP column once,
from the Parquet files' min/max statistics where they cover it (Delta and
Iceberg write them), else with one range predicate over the read, and fails
with "<column> holds dates outside 0001–9999 (<count>, e.g. <value>); the
reference's calendar covers 0001–9999. Filter them, or read the column as
text." (`sverify.engine.Connection.put`).

Outside the range the engines disagree: DuckDB and Polars give
`date_part('year')` 0 and 10000, but `strftime` of year 10000 is
`+10000-01-01` on Polars and Spark, and the reference has no year 0. So the
reference raises there, as it does for date arithmetic (#251), and picks no
value.

Each 1.0 engine reaches the reference natively inside the range and with
one guard outside it:

| engine | inside 0001 to 9999 | outside | type the writer pins |
|---|---|---|---|
| DuckDB | native ([duckdb-calendar-range](../engines/duckdb/facts/duckdb-calendar-range.json)) | computes; the SQL guards | `TIMESTAMP` (µs) |
| Polars | native ([polars-calendar-range](../engines/polars/facts/polars-calendar-range.json)) | computes; the translation guards | `Datetime("us")`; `"ns"` covers only 1677 to 2262 |
| Spark | native ([spark-calendar-range](../engines/spark/facts/spark-calendar-range.json)) | computes; the SQL guards | `TIMESTAMP_NTZ`, session time zone UTC |
| Snowflake | reachable by a shim, probe pending: parts in year 1 are right and sverify truncates weeks itself (private facts); month, quarter and year truncation at the ends is not recorded | computes (years 0 to 302024); the SQL guards | `TIMESTAMP_NTZ` |

The facts record the probe points: 0001-01-01, the leap days 0004-02-29,
1600-02-29 and 2000-02-29, 1900-02-28 and 1900-03-01, both sides of the
Gregorian switch (1582-10-04 and 1582-10-15) and 9999-12-31, each at
23:59:59.999999. `Time.lean`'s `#guard`s and `test_time.py::test_d32_probe_points`
check the same points.

In the model: `Time.tsMin` and `Time.tsMax` replace `nsMin`, `nsMax`,
`nsDayMin`, `nsDayMax`, `partMin`, `partMax`, `chronoDayMin` and
`chronoDayMax`. `Time.datePart` is `NULL` outside the range, where
`UnFn.issue` now raises (`datePart`, `dayPart`); `UnFn.mayIssue` reports it
unless the operand's bounds are inside the range. A column's type gives
those bounds (`ContractCheck.typeEnv`: a DATE in `dayMin` … `dayMax`, a
TIMESTAMP in `tsMin` … `tsMax`, counted in the column's own unit), so a column
read discharges it. `UnFn.mayIssue_sound` covers
the new rows with the existing `rangeIssue_sound`. `Infer.atIssue` infers the
range as a precondition.

Consequences:

- A `date_part` raises only on a computed argument: on the catalogue's 136
  queries the checker reports one such `date_part` issue, and TPC-H Q09's
  `EXTRACT(YEAR FROM o_orderdate)` stays proved. The SQL writers still emit
  the guard on every `date_part` (35 on the catalogue's DuckDB SQL, 480
  guards in all, from 445) until the checker's discharged issues reach the
  Polars writer (#1174) and DuckDB's (#1169), which drop those on column
  reads.
- Truncation and parts of timestamps from 1677 back to 0001 and from 2262 to
  9999 run on every 1.0 engine, where they raised before.
- `strftime`'s `%Y` is always four digits.

Why: the old ranges were DataFusion's, which sverify no longer supports
(2026-11-09). The SQL standard's timestamps are the reference's dates', which
every 1.0 engine represents.

### D33. Unused

The number is unused. For an hour on 2026-11-08 it named the decision that is
now D37 (commits `b7281220` and `b202090f`); D37 took its place, and D33 was
not reassigned so that the numbers cited in commits stay unambiguous.

### D34. An option differs from the reference only on its scope

Decided 2026-11-08, by the maintainer after the theory review.

Each option differs from the reference only on its scope, a predicate on the
call's arguments and reference result stated beside the option. Engine rows
are statements about the scope; agreement outside it is the function's base
row. A plan depends on an option only where a call may be in its scope.

In the model, `optionScope` (`core/Sverify/Core/Scopes.lean`) states each
option's scope, one row per option of the catalogue in its order, and
`Rel.AllowedP` reads it: a call (`CallExtra`) or an aggregate (`AggExtra`)
takes another value than the reference's only where its table allows one of
its group's options a behaviour the reference does not and the call is in
that option's scope. A scope may be wider than where the behaviours differ,
never narrower; one not pinned down yet is every call.

| Option | Scope |
|---|---|
| `overflow` | the exact result is outside the type's range: a `SUM` outside its own type (`Measure.sumOk`: 64 bits for integers, its digits for decimals), the other aggregates outside 64 bits |
| `on_division_by_zero` | the divisor is zero |
| `division_type` | the operands have opposite signs and the remainder is not zero |
| `min_mod_neg_one` | `MIN % -1` |
| `nan_creation` | the arguments are not NaN and the IEEE result is: `∞ − ∞`, `0 · ∞`, `∞ / ∞`, `0 / 0`, `fmod(±∞, y)`, `fmod(x, 0)`, a `SUM` or `AVG` of `+∞` and `−∞`, a variance, standard deviation, covariance or correlation of an infinity, a `QUANTILE_CONT` between a `-∞` and a `+∞` neighbour (`AggFn.nanCase`) |
| `float_overflow` | the arguments are finite and the correctly rounded result is infinite |
| `zero_sign` | an argument or the reference result is a zero (underflow, `x − x`, a sum rounding to zero) |
| `round_zero_sign` | the reference result is a zero (`round(-0.4)`, `ceil(-0.4)`) |
| `pow_one_inf` | `power` of `±1` to `±∞`, or of `1` to NaN |
| `nan_equality`, `nan_order` | an argument is NaN, or holds one |
| `nan_kind` | an argument or the reference result is NaN |
| `on_domain_error`, `on_log_zero`, `substring_range`, `cast_failure`, `date_range` | the reference reports the issue at the call (a domain error, a failed cast, a date out of range) |
| `negative_start` | a negative start |
| `zero_start` | a start of 0 ([D83](#d83-a-substrings-start-of-0-is-an-option)) |
| `null_handling` | an argument is NULL |
| `empty_group_aggregates` | a `SUM`, `array_agg` or integer `AVG` of no values (`emptyReads`; a double `AVG` is narrowed out, 2026-12-12, ruling 414) |
| `avg_int_result` | an `AVG` with an integer result (`AggFn.iavg`); a `SUM` never meets it |
| `stat_degenerate` | the reference's statistic is NULL for too few values or a constant side, or a population variance or deviation of exactly one value that is NaN or infinite (`AggFn.degenerate`) |
| the others (`rounding`, `sum_order`, `stat_algo`, `tie_*`, `shift_range`, …) | every call |

Amended 2026-11-29 (ruling 295): `stat_degenerate`'s scope narrowed from every
call to the reference's NULL branches (`varNull`, `covNull`, `corrNull`, which
the evaluators branch on) and the one extra a fact shows engines differing on
(duckdb-var-pop-one-value, polars-var-pop-one-nan). `Rel.Allowed` and the
reference are unchanged.

`sum_order`'s true scope is a sum that is not exact; it is every call until
the analyses can tell. An engine's own order of additions, overflow to `±∞`
on the way included, is `sum_order`'s (`FloatSums`), so `agg.fsum`'s
`nan_creation` and `float_overflow` are about the correctly rounded sum.

Consequences:

- `Rel.AllowedP` only narrows. `Rel.allowedP_reference`, `Rel.AllowedP_mono`
  and `Rel.AllowedP_transfer` keep their statements.
- The engines' functions show each of their deviations in an option's scope
  (`Profile.duckdb_withinOk`, `Polars.impl_within`). DuckDB's
  `fmod(x, 0)` is NaN under `nan_creation`, since its table gives `fp.mod`
  no other `on_division_by_zero`; Polars's NaN for `power` is a domain
  error's (`on_domain_error`), since `power` has no `nan_creation`.
- A call reads only its group's options that apply to it (`optionApplies`,
  `optionApplies_of_scope`), so a `SUM` does not read `avg_int_result`
  (`ctorReads`, `Rel.reads`, `Rel.AllowedP_transfer`).
- A plan's option dependency report keeps an option only where a call may be
  in its scope, from the arguments' abstract values (`Expr.eval_dead`,
  `Rel.AllowedP_transfer_live`, a follow-up), and reports the function's
  base row's evidence where every option is dead.

### D35. Engine summation orders are bounded sets

Decided 2026-11-08 (#929): approved by the theory advisor, to whom the
maintainer delegated the sign-off.

`SumOrder b vs c`, the doubles a double `SUM` gives under a `sum_order`
behaviour, bounds every behaviour but `EXACT`. On `n ≤ 2³²` finite doubles
whose `2 · Σ(|xᵢ| + 2⁻¹⁰²²)` stays below the largest double, the sum is finite
and within `(γₙ + u) · Σ(|xᵢ| + 2⁻¹⁰²²)` of the exact sum, `u = 2⁻⁵³`,
`γₙ = nu / (1 − nu)` (`SumBound`). Stated in units of `2⁻¹⁰⁷⁴` and multiplied
out, it is an exact inequality on integers, so it needs no rounding of its
own.

- `ANY` and `PAIRWISE` keep their trees (`FloatSums`) and `SEQUENTIAL` its
  permuted sequential sum, each with the bound.
- `COMPENSATED` (Kahan's sum, Polars) and `SCALED_CONSTANT` (a constant run's
  `fl(k · x)`, DuckDB) were any double. They are now the bound alone and
  exactness on small integers: no theorem of the core reads their shape
  (`TreeSum.const` is float-bounds').
- `AvgOrder` follows: a sum within the bound, divided by the count.
- `EXACT`, the reference's order (D25), is unchanged.
- Window sums take their frame's `SumOrder` (`WinFn.AllowedP`): `TREE` and
  `RECOMPUTE` sum each frame's own values. `RUNNING_ADD` is a running state
  over the partition's prefix that never removes a row (duckdb-window-sum-order,
  spark-window-agg), so its value at a row is a sum of exactly the rows
  before it, the frame of the growing windows it runs: the prefix bound is
  the frame's, by those facts. A sliding sum (`SLIDING`) stays any value.

What stays trusted: the engines' algorithms meet the bound. `StdModel`'s
theorems in `float-bounds` justify it on the engines' facts
(`StdModel.Summed.near`, `epsilon_sum_cr`, `Rnd.kahan_near`), as the
`sum_order` rows' evidence. #1196, the bridge from float-bounds to the core,
retires it.

Why: `Rel.AllowedP` is the set the soundness theorems quantify over. A
behaviour that allows any double made every contract on a double `SUM`
unprovable at the plan level on DuckDB and Polars, although both algorithms
are bounded. `SumOrder.bound` reads the bound as a range the abstract domain
computes (finite, in `[sumLo, sumHi]`), which cuts `nan_creation`,
`float_overflow` and the NaN cases of a comparison downstream (D34), and the
margin check's theorem over its plan reads the same set.

Amended 2026-11-21 (#1787, ruling 242): the bound also holds of the canonical
codes. `SumBound` is `SumBoundRaw` of the codes as they are and of the
canonical codes (`-0.0` read as `+0.0`). IEEE 754 addition treats the two
zeros alike but for the sign of a zero result, so an engine's sum of a group
is, up to `canon`, a sum in the same order of its canonical values. A group
holding `-0.0` meets the second clause's premise where it fails the first's.
No axiom is added, and the reference does not change.

Amended 2026-11-19 (#1608 12b-1): in `SumOrder`, the behaviours with no
shape (`SCALED_CONSTANT`, `COMPENSATED`) are the bound and exactness on small
integers: where every double of `vs` is an integer and `Σ |vᵢ| ≤ 2⁵³`
(`SmallInts`), `canon c` is the exact sum's. `AvgOrder` inherits it through
its sum. The shaped behaviours prove it (`SumOrder.int_exact`), and a mean
of such values is the reference's (`AvgOrder.int_exact`), so a double `SUM`
or `AVG` of converted integers with `N · max M 1 ≤ 2⁵²` has no tolerance
(`Epsilon.intMeanExact`). `float-bounds` backs the conjunct as
`Summed.near` backs the bound: `StdModel.Summed.int_exact`, under the model
hypothesis `StdModel.ExactInts` (integers up to `2⁵³` round to
themselves). The reference's `EXACT`, `Rel.eval` and the reference's
`Rel.Allowed` do not change. Engine profiles narrow on such sums, on each
engine's evidence (`engines/*/tests/test_*int_sums.py` over
`python/tests/_int_sums.py`; Snowflake's recorded privately).

### D36. Doubles have one zero and one NaN

Decided on [#89](https://github.com/AlexanderNenninger/sverify/issues/89), merged 2026-10-31, and on #209.

The reference profile reads doubles with one zero and one NaN where rows are
compared for identity: `zero_sign` `ONE_ZERO`, `nan_kind` `ONE_NAN`,
`nan_equality` `NAN_IS_NAN` and `nan_order` `GREATEST`, above `+∞`. `-0.0 = 0.0`
in a comparison, and `GROUP BY`, `DISTINCT`, joins, partitions and sorts see
one zero and one NaN. Values stay raw elsewhere: a read gives the stored
double and a scalar operation gives IEEE's result. D31's correction has the
full rule: domains and casts read one zero, so `ln(-0.0)` raises and
`CAST(-0.0 AS BIGINT)` is `0`, and a `DISTINCT` row, a `GROUP BY` key, `MIN`
and `MAX` may be any member of the class or the canonical value. Where the
plan asks for IEEE division (`on_division_by_zero: IEEE`, D39), `1.0 / -0.0`
is `-∞`; the reference's own `/` raises at a zero divisor of either sign (D31's
correction; D39: "The reference keeps `ERROR`"). The core keeps both zeros and
the signed NaNs ([The value domain](core-semantics.md#the-value-domain)); the
reference applies `FloatFormat.canon` at the identity boundaries only.
Substrait's YAMLs leave the grouping and
order of `-0.0` unspecified and compare NaN by IEEE's rules, so this is an
override ([Overrides](portable-semantics.md#overrides)).

Why: SQL users expect `-0.0 >= 0` and a NaN equal to itself, and DuckDB,
Polars and Spark compare NaN so (`nan_equality` `NAN_IS_NAN` in their
tables); IEEE's NaN, unequal to itself,
would split `GROUP BY` and `DISTINCT` and drop rows from joins.

Correction, 2026-11-15 ([#1446](https://github.com/AlexanderNenninger/sverify/issues/1446)),
by the theory advisor, applying D31's correction:
as first written, this decision had the reference apply `canon` "to every
input and output" and give `1.0 / -0.0 = inf`. D31's correction of
2026-11-09 replaced that rule: `canon` applies only at the identity
boundaries, values stay raw, and the code follows it (`Expr.lean`'s
`fdivIeee` is `FloatCode.fdiv`). The text above is D31's rule; the decision
keeps its number.

Amended 2026-11-29 by the maintainer (ruling 300): where this decision gives a scalar operation IEEE's result, that is `Rel.eval`'s rule. The promise is the class ([D47](#d47-raise-value-or-open-where-engines-differ)'s rule 1, as amended). One zero and one NaN at identity boundaries are unchanged.


### D37. No operation creates a NaN

Decided on #185 ("no newly created NaNs") and [#257](https://github.com/AlexanderNenninger/sverify/issues/257), closed
2026-11-02.

No operation creates a NaN. An operation on non-NaN inputs whose IEEE
result is NaN is an issue (`Issue.domain`, `nan_creation = ERROR`), which
`verify` rules out or checks on the data; on the rows a precondition
excludes, `Rel.eval` keeps IEEE's value (NaN), as it keeps ±∞ under #575.
Under a verification profile that sets `nan_creation = NAN`, no issue fires
and the value is NaN. A plan that asks for IEEE division by zero (D39) makes
`0 / 0` such a NaN creation too: it raises under the reference, and only a
profile with `nan_creation = NAN` (DuckDB's) gives the NaN.

Why: with no NaN in the inputs (`~_.v.isnan()` in `requires`), there is
none in the outputs. Engines give NaN, NULL or an error there, and a plan
proved to never raise reaches none of them, so no engine needs a shim
([D21](#d21-tighten-the-reference-where-it-stays-practical)).

### D38. No operation on finite doubles overflows to infinity

Decided on [#575](https://github.com/AlexanderNenninger/sverify/issues/575), closed 2026-11-04.

A `±∞` from the data passes through. An operation on finite doubles whose
IEEE result is `±∞` raises: `+`, `-`, `*`, `/` and `power` that overflow
(`1e308 * 10`, `power(10, 400)`, `power(0, -1)`), `exp` past `709.78`, and a
`SUM`, `AVG`, variance, covariance or correlation of finite values that
overflows (`Issue.infinite` in `Safety.lean`). `verify` rules the error out
by an inferred precondition: proved from the bounds where they do it,
otherwise listed in `Report.assumed` and checked on the data. `Rel.eval`
keeps the IEEE value on the rows the precondition excludes, so the lift of
DuckDB's SQL with `semantics="duckdb"` states DuckDB's result exactly.

Why: with no NaN and no `±∞` in the inputs, there is none in the outputs,
and every floating result has a usable bound. Substrait's YAMLs leave the
overflow unspecified ([ST-9](upstream/bugs/ST-9.json)), and the
precondition rarely bites real queries (D21).


### D39. Division by zero has an IEEE value

Decided 2026-11-09 (theory advisor), within D31's correction.

`on_division_by_zero` gains the value `IEEE`. With it, `x / y` is IEEE 754's
quotient on the raw codes (`BinFn.fdivIeee`): by `0.0` or `-0.0` it is `±∞`
with the sign of the dividend XOR the sign of the divisor. It reads the
divisor's raw sign as a scalar operation does (D31), with no comparison of
`y` with zero. `0 / 0` and `±∞ / ±∞` create a NaN, so they raise under D37
(`nanCase`); only a profile with `nan_creation = NAN` gives the NaN, as
DuckDB's run profile does. An overflow of finite operands to `±∞` raises as
D38 says; a quotient by zero takes the option's value and raises no overflow
(`BinFn.infIssue`). The reference keeps `ERROR` and D37 unchanged: a portable plan raises at
any zero divisor and creates no NaN. DuckDB's IEEE operations are this
division, so the lift of DuckDB's `/` with `semantics="duckdb"` writes the
option, with `0 / 0` and `±∞ / ±∞` as NaN, as DuckDB gives them
(`DuckDBSQL.fdiv_of_canon_zero`). A Substrait plan spells it as
`divide` with the option, which the parser reads as `fdivIeee`.

Amended 2026-11-29 by [D76](#d76-the-reference-raises-where-a-zeros-member-decides-the-result)
(U-2026-11-29-d76-division-nonzero): IEEE division raises at a zero divisor, of either zero, as
`/` does (`divByZero`), `0 / 0` included. Its `±∞` would tell the two zeros apart. What stays
of `IEEE` is `±∞ / ±∞`, NaN under a profile with `nan_creation = NAN`.

Why: DuckDB gives `1.0 / -0.0 = -∞` (duckdb-float-signs). With one zero at
comparisons (D31), no expression of comparisons can tell the divisor's sign,
so the reference could not state DuckDB's division, and the lift had to
refuse `/` and everything built on it (`round(x, d)`). A dedicated operation
exposes `FloatCode.fdiv`, which is IEEE on every code already, and no other
expression gains access to the sign of a zero.

### D40. `power(±1, ±∞)` is C's `pow`

Decided 2026-11-09 (theory advisor).

`pow_one_inf` is IEEE 754's choice between `pow` and `powr` at their one
disagreement on numbers: `power(±1, ±∞)` and `power(1, NaN)`. `pow` (C's,
`ONE`) gives `1`; `powr` (`NAN`) gives NaN, as Java's `StrictMath.pow` does.
The reference is `ONE`: it computes `power` with C's `pow` on the raw doubles
(`FloatCode.lift₂ Float.pow`), as DuckDB and Polars do
([duckdb-pow-one-inf](../engines/duckdb/facts/duckdb-pow-one-inf.json),
[polars-pow-one-inf](../engines/polars/facts/polars-pow-one-inf.json)). Spark's profile
is `NAN` ([spark-math-domain](../engines/spark/facts/spark-math-domain.json)); its writer
refuses double `power`, so no portable plan meets it there. The scope is
`powOneInf` (`core/Sverify/Core/Issue.lean`). No reference value changes.

Why: an option states both engines' values, where a raise would take `1` from
the plans that DuckDB and Polars compute alike.

Note (2026-11-19, theory advisor, ruling 163): `pow_one_inf` is `power`'s alone, so
`power` of doubles is the group `fp.pow` and `atan2` the group `fp.atan2`, where both were
in `fp.elem`; the unary functions stay there, without `pow_one_inf`. Routes class by
(group, option), so every unary function had inherited Spark's refusal of an option it
never reads. No reference value or allowed set changes.

Also decided: `float_to_int`'s scope reaches `floor`, `ceil` and one-argument
`round` (`fp.floor`, `fp.round`), where an engine returns a `BIGINT` (Spark: NaN
is `0`; `±∞` and values past 64 bits overflow,
[spark-floor-ceil-bigint](../engines/spark/facts/spark-floor-ceil-bigint.json)). The
reference stays a double, and the `BIGINT` is the writer's cast.

### D41. `modulus` of doubles accepts `division_type: FLOOR`

Decided 2026-11-15 (theory advisor).

`TRUNCATE` stays the default: `sverify_fmod`, C's `fmod`, exact. A plan that
states `division_type: FLOOR` on `modulus` of doubles means the expression
`a - b * floor(a / b)` in the reference's own double operations
(`Expr.floorFmodOf`, `engines/polars/Sverify/Polars/Profile.lean`), each
operation rounded and raising where it raises. It is not the correctly
rounded floored remainder: `1e20 % 3.0` is `0.0`. `Rel.eval` and `Rel.Allowed`
do not change.

Why: Polars's `%` of doubles computes this expression
([polars-double-modulus](../engines/polars/facts/polars-double-modulus.json)),
over its own `/` whichever kernel that takes
([polars-scalar-divisor](../engines/polars/facts/polars-scalar-divisor.json)).
No engine computes a correctly rounded floored remainder of doubles natively.
The template uses the reference's own operations, so every engine computes it,
and no plan the reference accepted before changes meaning.

### D42. The reference's value of the options no earlier decision states

Signed 2026-11-15 by the theory advisor ([#1446](https://github.com/AlexanderNenninger/sverify/issues/1446)).
It states what `Profile.reference.table`
(`core/Sverify/Core/Options.lean`) does and changes no behaviour.

Amended 2026-12-12 by ruling 414: `ntile_spread` and `null_join_keys` left the
core and this table. Each had one behaviour any engine is recorded to compute,
so neither stated a choice. A `NULL` join key matches nothing, as D26 reads
`=`, and `NTILE` spreads its remainder as the SQL standard does (#3571).

An option enters the core with the reference's value for it recorded as a
decision. These options had none: some were named nowhere in this record,
others only in D34's scope table, which gives their scope and no value, or in
a decision that names the option without its value. The reference's value of
each is:

| Option | The reference's value | Decided by |
|---|---|---|
| `division_type` | `TRUNCATE`: the remainder takes the dividend's sign; `FLOOR` is taken for integer `//` and `%` (`int.div`, `int.mod`) and for `%` of doubles (`fp.mod`, D41) where the plan asks; double division has no `FLOOR` | `Int.tmod`, `FloatCode.fmod`; D41 for doubles |
| `min_mod_neg_one` | `ZERO`: `MIN % -1` fits and is `0`; DuckDB's raise is its own (duckdb-R15-int-modulus) | D2 admits DuckDB's raise as an engine's extra raise; the value is this decision |
| `overflow` | `ERROR` at the declared width; `SILENT` or `SATURATE` on `int.arith` (`+`, `-`, `×`, negation) where the plan asks; refused on decimals | #202, #241 |
| `shift_range` | `DROP_BITS`; DuckDB's raise at `<<` is its own | D3 names the option; D2 admits DuckDB's raise |
| `decimal_rescale` | `TIE_AWAY_FROM_ZERO` when a result scale is smaller than the exact one | this decision |
| `round_zero_sign` | `ANY`: either zero, observed up to `canon`; `eval` gives IEEE's zero | D34 (scope); the ruling of 2026-11-09 in duckdb-R15-round, amended by [D75](#d75-the-reference-keeps-ieees-zero-under-rounding) |
| `negative_start` | `LEFT_OF_BEGINNING` where the plan asks (`Text.substr`), `WRAP_FROM_END` otherwise (`Text.substrWrap`); `ERROR` is not modelled | #209 |
| `zero_start` | `LEFT_OF_BEGINNING`: position 0 is before the first character | [D83](#d83-a-substrings-start-of-0-is-an-option) |
| `char_set` | `UTF8`; `ASCII_ONLY` is refused | this decision |
| `float_to_int` | `TRUNCATE` | D40 gives only its scope; the value is this decision |
| `cast_failure` | `THROW_EXCEPTION`, also for an unspecified `failureBehavior`; `RETURN_NULL` where the plan asks | this decision |
| `rounding` | `TIE_AWAY_FROM_ZERO` at `fp.round`, beside `TIE_TO_EVEN` elsewhere (native doubles) | #335; D5 for `TIE_TO_EVEN`; [D55](#d55-a-sql-cast-of-a-double-to-an-integer-rounds-half-to-even-as-a-composition) for `TIE_TO_EVEN` at `fp.round` |
| `quantile_interp` | `BETWEEN` | D13 names the option without a value; the value is this decision |
| `on_domain_error` | `ERROR`: outside its domain an elementary function raises | D37 |
| `on_log_zero` | `ERROR`: a logarithm of zero raises; the core also holds Spark's `NULL` (2026-12-12, ruling 414) | D37 |
| `window_sum_algo` | `RECOMPUTE`: the frame's sum is computed anew | D25's note of #1032; D35 |
| `case_sensitivity` | `CASE_SENSITIVE`: string matching is case-sensitive; the other values are refused | this decision |
| `null_handling` | `ACCEPT_NULLS` (`concat` with a `NULL` is `NULL`); `IGNORE_NULLS` is refused | this decision |
| `date_range` | `ERROR`: date arithmetic past 0001-01-01 … 9999-12-31 raises | D32 |
| `time_interval_months` | refused: `TIME ± INTERVAL` with months has no value | this decision |
| `list_null_order` | `NULL` in `<` of lists; `GREATEST` in `ORDER BY`, `MIN` and `MAX` (`agg.order`) | #207 |
| `avg_int_result` | `DECLARED_TYPE`: the plan's output type, `fp64` or `i64` truncated | this decision |
| `clustered` | `ADJACENT`: equal keys are adjacent, the groups in any order | the `CLUSTERED` direction of Substrait's `relations/basics.md` |
| `distribution` | `SAMPLE` unless the plan asks for `POPULATION` | #54 |
| `empty_group_aggregates` | `NULL`: a `SUM` of no values or of `NULL`s only (the YAML's `sum`; `sum0` is `0`) | this decision |
| `string_positions` | `ONE_BASED_CHARS`: characters from 1, the YAML's | this decision |
| `substring_range` | `ERROR`: an offset outside `[-2³², 2³²)` or a length of `2³²` or more raises | #336 (`core/Sverify/Core/Text.lean`) |

Why: the rule is that the reference changes only through a recorded decision
and an option enters the core with its value recorded. The rows whose "Decided by" is this decision were never ruled on in this record; they record the values as of 2026-11-15, and a later decision changes one as D17 describes. A test (`tests/test_decisions_name_options.py`)
keeps every option of the core named in this file.

### D43. Text the engines map differently is an issue, `nonAscii`

Amended 2026-11-18 by [D51](#d51-case-mapping-has-the-value-the-engines-agree-on):
`UPPER` and `LOWER` leave this decision for `case_mapping`. The rest stands.

`UPPER`, `LOWER`, `ILIKE`, `reverse`, `ascii`, `levenshtein` and a regular
expression with a class (`\d`, `\w`, `\s`, `\b`) give Rust's values on ASCII
text, and the engines give their own elsewhere: DuckDB maps `ß` to `ẞ` where
Rust gives `SS`, and Rust's `\s` includes the vertical tab where RE2's does
not. The reference raises where the engines can differ, as
`Issue.nonAscii` (`core/Sverify/Core/Issue.lean`), under the option
`non_ascii_text` (`ERROR`, `COMPUTE`; the reference's value is `ERROR`).
`COMPUTE` says an engine gives a value where the reference raises. The
option names no table, so an engine profile states its own mapping.

The condition is `Text.isAscii`, and for a class regular expression
`Text.classesDiffer`: ASCII without the vertical tab (`Text.isPlain`). The
analysis carries it as two flags of `AVal` (`ascii`, `plain`), set by a column
declared ASCII in the checker's request (`"text"`, trusted as the schema's
nullability is) and by a literal's text, and `UnFn.mayIssue` and
`BinFn.mayIssue` report `nonAscii` unless every text operand has them. For
each reported issue the checker infers the base-table text columns that must
be ASCII (`Infer.asciiNeeds`), and Python renders the precondition and checks
it on the data (`Report.check_inputs`). The writers' guard raises on the same
predicate, so the run-time behaviour does not change and the report now lists
what the written SQL raises on (S9, #1484).

Why: the guard was the one writer check that no issue stated, so a plan with
`UPPER` over an unconstrained column reported nothing and the run raised on
the first accented name. `assumed` was rejected as the mechanism: an
assumption the model does not state leaves the invariant with an exception.
Plans with these functions on text not known to be ASCII move from proved to
an inferred precondition under every `semantics`; a per-engine value, and the
guard narrowing to the characters that differ, are later and rest on facts.

The option sits on the group `str.ascii` (`reverse`, `ascii`, `levenshtein`,
`ilike` and the regular expressions; D51 moved `upper` and `lower` to
`case_mapping` on `str.case`), because a profile transfer reads options by
group: it gives a call every option of its group, so an option sits on the
groups whose functions can report its issue, and `str.plain` (`length`,
`repeat`, trims) and `str.opaque` (`md5`, `sha256`) carry none. A `#guard` in
`Scopes.lean` ties a function's group to its issue. The transfer is static:
under `semantics="substrait"`, where `non_ascii_text` allows `COMPUTE`, those
seven functions are unproved on the option whether or not the column is
declared ASCII, as `substring_range` is on `str.sub`; a transfer that skips a
raise option whose issue the analysis rules out is a follow-up.

### D51. Case mapping has the value the engines agree on

Approved 2026-11-18 by the maintainer. It replaces D43's raise for `UPPER` and
`LOWER`; D43 landed first as written.

`UPPER` and `LOWER` map a character as DuckDB, Polars and Spark all map it, and
raise on a character they map differently or that one of them does not know
(D47, rule 4). The raise is the issue `Issue.caseDiffers`
(`core/Sverify/Core/Issue.lean`) under the option `case_mapping` (`ERROR`,
`COMPUTE`; the reference's value is `ERROR`, Substrait's `COMPUTE`).
The tables are generated from one fact per engine and version
(`python -m sverify_dev.case_mapping`: `core/Sverify/Core/CaseTable.lean` for
the reference, `python/src/sverify/_case_tables.py` for the writers' guards and
the inferred precondition) and are the intersection over the supported
versions. A mapping that changes a string's length is outside the table.

The alphabets are per function. `UPPER` raises on a string that holds one of
the 157 scalar values DuckDB, Polars and Spark map differently
(`engines/case-differences.json`); `LOWER` on one of 56, or on every
`Σ` (U+03A3), 57 in all. Every other scalar has the one scalar the three give,
1,423 for `UPPER` and 1,431 for `LOWER`, and a scalar none maps stays as it is.
`LOWER` raises on every `Σ` until the facts on its context (the final sigma
reads each engine's Cased and Case_Ignorable sets on both sides) exist; the
exact set is a later narrowing. No set is coarser than a scalar list: the
facts cover every scalar, and a raise stays small and guardable (D47, rule 4).
ASCII text is in neither set, so a column declared ASCII proves as under D43.

The precondition names the agreed alphabet. Two declared column facts state
it, one per function (`upper_agreed` and `lower_agreed` in the checker's
request, `AVal.upperAgreed` and `AVal.lowerAgreed`): the column is in that
function's agreed alphabet, none of its scalars in the function's raise set.
The request holds a list of facts per column, under the key `text`
(`"ascii"` and `"plain"` are facts in it). ASCII gives both
(`Text.upperRaises_of_isAscii`, `Text.lowerRaises_of_isAscii`). Python renders
the inferred precondition as one native regular expression class per engine
and checks it on the data.

`ILIKE`, `reverse`, `ascii`, `levenshtein` and the regular expressions keep
D43. Regex classes follow by the same method under this number once their facts
exist. `ILIKE` stays under D43 until its fold facts exist, one per engine: if
every engine folds both operands with its own `lower`, it moves under `LOWER`'s
set, on the pattern as well.

Spark's writer calls `collate(upper(collate(x, 'UNICODE')), 'UTF8_BINARY')`:
the plain function follows the JVM's default locale (`tr`, `az` and `lt` map
`i` and `I` otherwise) and the collated form does not. Snowflake's writer
refuses `UPPER` and `LOWER` of anything but a literal until its facts, kept
privately, show the table. The ICU bundled with pyspark 4.0 and 4.1 lacks 28 scalars per
direction that 4.2 and later map; every one is in the raise sets, so the guard holds on all
of them (`spark-case-collated`).

Why: real text is rarely ASCII, so D43's precondition bites, against D21's own
condition. The engines agree on almost every letter.

Recomputes sinks: no

### D44. `replace` with an empty pattern is the string unchanged

Decided 2026-11-17 (the maintainer, on the theory advisor's recommendation,
#1508).

`replace(s, '', r)` is `s`: an empty pattern matches nowhere. It is `NULL`
where `s` or `r` is `NULL`, as for any pattern. `Text.replace` changes for
this case only; a non-empty pattern is Rust's `str::replace` as before.

Why: the reference's value is one every engine gives natively or by a cheap
shim. DuckDB returns the string unchanged
([duckdb-replace-empty-pattern](../engines/duckdb/facts/duckdb-replace-empty-pattern.json)),
and so does a constant fold on Polars, whose own `replace_all` inserts the
replacement at every character boundary
([polars-string-natives](../engines/polars/facts/polars-string-natives.json)).
Both frontends take only constant patterns, so the empty pattern is known when
the plan is written, and the writers fold it. The core gains no option, and the
raise set stays the small guardable one. The Substrait YAML leaves the case
unspecified ([ST-17](upstream/bugs/ST-17.json)).

### D45. `QUANTILE_DISC` picks a member of a class, as `MIN` and `MAX` do

Approved 2026-11-17 by the user, on the theory advisor's proposal (the ruling
on [#1512](https://github.com/AlexanderNenninger/sverify/issues/1512)'s zero sign).

`QUANTILE_DISC` selects one of its values by comparison, as `MIN` and `MAX`
do. Where the selected value is a double whose class has more than one member
(a zero, a NaN), the reference allows the value `AggFn.apply` selects, any
member of the group in that class, or the class's canonical value
(`AggFn.Picks`, `AggFn.classPick`). `AggFn.apply` keeps its pick. A value of
any other kind is alone in its class, so nothing else changes
(`AggFn.Picks.eq`).

Why: before this decision the reference fixed `QUANTILE_DISC`'s member of a
class to the raw-least (`sortVals` breaks ties by codes), and DuckDB returns
`-0.0` or `+0.0` by row order and thread count, outside `Allowed`. D31 already
opens the class for `MIN` and `MAX`; this extends its rule to the remaining
order statistic. It widens no verdict: a quantile is neither order-free nor
sorting, so `Rel.detPlan` already answers false for a plan with one, and the
contract analysis bounds a double by its canonical code.

Amended 2026-11-17 (the theory advisor's rulings on D45's windows, entries 28
and 34; the user's approval is pending on the pull request): windows join.
A window's `MIN`, `MAX` and `QUANTILE_DISC` over a frame allow what
`AggFn.Picks` allows over the frame's values, in the frame's order
(`WinFn.Allowed`); every other window function keeps its value, and a
windowed `QUANTILE_CONT` keeps its pin. `Rel.Allowed`'s and
`Rel.OrderAllowed`'s window cases admit any such result (`windowRowsA`), and
`WinFn.AllowedP` no longer pins a window's `MIN` and `MAX`. Why: D31's text
never named a group, and DuckDB's `duckdb-minmax-zero-sign` contradicts the
pin. Where the class-picking functions' arguments hold no doubles, a window
gives `windowRows` alone (`windowRowsA_eq`), and every admitted result is
`windowRows` up to each window value's class (`windowRowsA_canon`).
`Rel.detPlan`'s window case gains the aggregate case's guard
(`WinFn.pickFixed`), so a plan with a windowed `MIN`, `MAX` or
`QUANTILE_DISC` over an argument that may be a double is no longer
certified deterministic at the exact level; it keeps the certificate at the
class level
([D48](#d48-a-result-is-determined-up-to-the-classes-its-observation-reads)).

Amended 2027-01-01 by the theory advisor (ruling 655, amendments D and E;
[#6583](https://github.com/AlexanderNenninger/sverify/issues/6583); the
maintainer may reverse it): `MODE` joins. It counts equal values as one, so its
result is a class, and the reference allows the value it picks, any other of the
measure's values in that class, or the class's canonical value (`Measure.Picks`),
in a group and over a window's frame. Why: the reference gave the picked row's
own value, which no engine keeps in every case. Spark always gives the
canonical value ([spark-mode](../engines/spark/facts/spark-mode.json)), DuckDB
over a `FLOAT`, a list or a struct
([duckdb-mode-ties](../engines/duckdb/facts/duckdb-mode-ties.json)), and Polars's
streaming engine over lists and structs
([polars-mode](../engines/polars/facts/polars-mode.json)). `Rel.eval` keeps its
value. A `MODE` whose argument may hold a double loses its certificate at the
exact level and keeps it at the class level. `FIRST` and `LAST` stay out: the
reference gives the row's value, and a profile that opens `tie_pick` allows
another member of its class
([D78](#d78-a-null-among-an-aggregates-values-agg_nulls)).

Recomputes sinks: no. `Rel.eval`'s values do not change.

### D46. An integer column's values lie in its declared width

Decided 2026-11-17 (theory advisor).

A value of an `i8`, `i16`, `i32` or `i64` column of the reference lies in its
type's range, -2^(w-1) to 2^(w-1)-1, by its type, as a DATE lies in 0001-9999
(D32). A source value outside it fails the read, named. A computed value
outside it is an overflow, as before (the Widths row of
[the reference semantics](portable-semantics.md)). The checker takes the
range as known (`ContractCheck.typeEnv`): a column read needs no inferred
precondition to fit its own width, and only a computed value can leave it.

The run checks each narrow integer column once, before any engine reads it
(`Report.check_inputs`). A physical integer type contained in the declared
one passes by its type. A wider one gets one range check over the read and
fails with a `PreconditionError` that names the column, the declared type,
the count and one value. It runs on `Report.run`, `run_sharded`, and an
incremental view's first load and each batch; a transform called on bound
tables is verified on the schemas the engine reports for them, so it declares
no type the data could exceed, and a view planned again after a schema change
(`_replan`) likewise.

DuckDB's `HUGEINT` is read as `DECIMAL(38, 0)`, whose values have at most 38
digits, and holds larger ones. Such a value fails the read too, also inside a
list or struct, where a date outside 0001–9999 does ([#6872](https://github.com/AlexanderNenninger/sverify/issues/6872)).
Of a table that an engine reads from its files, the files' statistics decide, or a
query over the column where they have none: Parquet writers store such values.

Why: the docs state the width of results and said nothing of a source value
outside the declared width. D32 settled the same gap for dates, and D46 has
its shape. It adds no option, no raise on a computed value and no engine
name. The range enters the checker only after the run establishes it on the
data, so the check on the run lands before the checker change.

### D47. Raise, value or open where engines differ

Decided 2026-11-18 (theory advisor).

Where the tier-1 engines differ on an input, the reference answers by the
first rule that applies.

1. The engines' values compare equal on every engine: the reference allows
   any of them (D31, D36, D45).
2. The input is a zero divisor, gives a result outside its type's range, or
   lies outside the function's real domain: the reference raises (D37, D38,
   D39). The precondition that excludes it is a standard one on the operands:
   non-zero, bounded, in the domain. A domain is the real function's, read
   with one zero, so `power(x, y)` with a negative `x` and a non-integer `y`
   raises for `x = -∞` as for a finite `x`, where IEEE 754 answers `+∞`.
3. The function has a defined value there: the difference is an option
   (D34), and the reference takes a value every tier-1 engine gives natively
   or by a cheap shim. Of several, it takes the one the most engines give
   natively, then Substrait's, then IEEE 754's or the SQL standard's. An
   engine that cannot reach the value has its writer refuse the function.
4. No value is reachable on every tier-1 engine: the reference raises, when
   a precondition on the inputs excludes the case and rarely bites real
   queries (D21), and the frontends refuse the function otherwise. Such a
   raise narrows as engine facts arrive.

Until a case has its decision, the frontends refuse it under the reference,
and `semantics="<engine>"` lifts that engine's value from a fact.

Read by this rule: `x / 0.0` and `x / -0.0` (rule 2, with D39's option),
`power(-∞, y)` (rule 2, D21's example), `power(±1, ±∞)` (rule 3, D40),
`replace` with an empty pattern (rule 3, D44), `float_to_int` (rule 3, D42),
`QUANTILE_DISC` of doubles (rule 1, D45), non-ASCII case mapping (rule 4,
D43).

Why: D21 raised where an engine differs and D40 took an option where two
engines agree, and no text said which applies when. The raise set stays
small and guardable, and a value two engines compute alike stays a value.

Amended 2026-11-29 by the maintainer (ruling 299): rule 1 holds at every
place a value occurs, a scalar function's result included, and no shim
exists to pick a member. The classes of values are a zero (`0.0`, `-0.0`),
a NaN (every sign and payload), and a list, struct or row whose parts are
members of their parts' classes. The classes of rows are D24's. A class
needs facts that every tier-1 engine treats its members as one; doubles
within a tolerance, decimals of one value at two scales, strings equal up
to NFC or case, and timestamps equal up to a unit are not classes.
`Rel.eval` picks one member (D31's raw values; D75 under rounding and
`abs`); that choice is the model's, not a promise. No function tells the
members apart under the reference: where a zero's member would decide a
result, the reference raises (D76). A `#guard` over the reference's
function table, computed after its issues, pins that list: none under the
reference. A double literal keeps its member, and a `CASE` returns the
value of the branch it takes unchanged, on every tier-1 engine
(duckdb-literal-sign, polars-literal-sign, spark-literal-sign), so a
`CASE` that writes a literal in place of a class's members fixes the
member (ruling 301). In DuckDB a bare `-0.0` is a `DECIMAL` and casts to
`0.0`; the writers spell a negative zero as a double.

### D48. A result is determined up to the classes its observation reads

Approved 2026-11-18 by the maintainer, on the theory advisor's proposal
(review C2).

A plan's result is determined when every result the reference allows is the
same up to row order and up to the member of each equivalence class of
[D31](#d31-double-arithmetic-is-exact-rounded-once) (`-0.0` and `0.0`;
every NaN). A place that only picks a member of a class leaves the result
determined: a `GROUP BY` or `DISTINCT` key over doubles, `MIN`, `MAX`,
`QUANTILE_DISC`, and their windowed forms
([D45](#d45-quantile_disc-picks-a-member-of-a-class-as-min-and-max-do)).
`Report.deterministic` reports this level, and refreshes and idempotent sink
epochs require it by default ([D10](#d10-determinism)): the default
observation reads one zero and one NaN, so no rerun it compares can differ at
a pick.

An observation that reads the members (`floats` and `zeros` both exact,
`Lenses.reads_members`) asks for the exact level. There each class pick
is an open place: the refusal names it and the two ways out, a class-blind
observation or a plan without the pick.

Both levels are proved. The exact level is `Rel.detPlan`
(`check_deterministic_sound`): every allowed result is `Rel.eval`'s up to row
order. The class level is `Rel.detClass` (`check_class_determined_sound`):
every allowed result is `Rel.eval`'s up to row order and `Row.canon`. A plan
where an expression reads a picked value and can tell the members apart
(none under the reference, where such a place raises by D76; an engine's own
function under `semantics="<engine>"` can) is not determined at the class
level, and the report names the expression.

Tie order, tie picks and an unordered `FETCH` are open at both levels
([D24](#d24-tie-order-is-open-and-determinism-is-proved) unchanged).

`floats="plan"` reads one zero and one NaN whether or not the plan has a
float bound (`Lenses.equal`). The refinement order (`coarser_than`),
which D18's check and the engines' rerun rows use, still compares `zeros` as
a component of its own: under `floats="plan"` or a tolerance it asks for more
than `Lenses.equal` can see, which is sound.

Amends: D10 (the default requirement is the class level); D20 (the
consumer's observation `q_det` chooses the level); D24 (determinism is a
proved property at two levels); D31's correction (the `noDoubles` guards
belong to the exact level); D45's last sentence (the certificate is kept at
the class level and dropped at the exact level).

Why: a refresh of `SELECT region, MAX(price) … GROUP BY region` over a double
`price` was refused, though no observation a refresh uses by default can
tell the results apart. The step from an observation to a level is
`observation.py`'s until the bridge to `Relation.Equiv` is proved
([trusted base](trusted-base.md)).

### D49. A value known from one engine is provisional

Decided 2026-11-18 (theory advisor).

A function whose reference value is stated from DuckDB's facts alone is
marked "DuckDB-defined" in [the reference semantics](portable-semantics.md).
It runs on DuckDB only: the other engines' writers refuse it and name
[#271](https://github.com/AlexanderNenninger/sverify/issues/271).
When a second tier-1 engine's facts arrive, D47 decides the value under a
D-number, and the mark goes. The rows marked are `round(x, d)`, the casts from
a string, `date_diff`, `lpad` and `rpad`; the owner of the table marks every
other row whose only support is a DuckDB fact.

A release states the count of DuckDB-defined functions.

Why: the reference belongs to no engine, and these rows said "as DuckDB
computes it" with no decision and no second engine's facts. The mark states
what is known, and the rule for new functions (Lean and DuckDB first) keeps
producing such rows.

### D50. The frontends lift `AND` and `OR` so a guard protects the next operand

Decided 2026-11-18, approved by the user.

`WHERE qty <> 0 AND total / qty > 1` reads as a guard, and SQL users write
it so. The SQL and Ibis frontends lift `p AND q` so that a raising operation in
`q` runs only where `p` is not FALSE, and `OR` likewise where `p` is not TRUE.
The core stays eager (D19), and `semantics="duckdb"` keeps DuckDB's eager
reading, where DuckDB raises.

The lift is the call `sverify_and` (`sverify_or`) over the operands, which the
parser reads as nested `CASE` (`Expr.andLift`, `Frontend/Guard.lean`):
`T_k = CASE WHEN p_k IS NOT FALSE THEN T_{k+1} ELSE 0`, ending in
`CASE WHEN p_1 AND … AND p_n THEN 1 ELSE NULL`, and the conjunction is
`T_1 = 1`. Its size is linear in the operands, and each operand is written
three times: twice in `p IS NOT FALSE` (`p IS NULL OR p`) and once in the
closing conjunction; a plain operand a fourth time, outside the chain. A lift
inside an operand is written three times a level. Operands that cannot raise
(`Expr.plain`, a syntactic check with no use of the analysis) stay outside; an
`AND` of plain operands stays the eager `AND`, and its plan does not change.

Proved (`Frontend/Guard.lean`, with the `OR` duals): on every row where the
eager `AND` returns, the lift returns the same (`Expr.andLift_refines`); where
an operand is FALSE and the operands before it do not raise, the lift is FALSE
whatever follows (`Expr.andLift_false`); an error in a reached operand still
surfaces (`Expr.andLift_error`); and the lift is TRUE, FALSE or NULL, so it can
be an operand (`Expr.andLift_boolVal`). The `andG` lemmas are the chain's case
lemmas. A constant subexpression that raises is outside the guard (D21,
`Rel.constIssues`): `x <> 0 AND 1 // 0 = 1` raises for the whole plan under the
lift as under the eager reading. The analysis refines the `THEN` branch by its condition and reads
`p IS NULL OR p` as a fact on a column (`x <> c`, `0 <= c < x`).

An engine runs the lifted plan on a recorded fact that its `CASE` evaluates the
taken branch alone; an engine or a shape without such a fact refuses it. The facts:
`duckdb-exec-short-circuit` (DuckDB runs it), `spark-exec-evaluation-order`
(Spark runs it, also with a subexpression twice in a branch) and
`polars-exec-when-eager` (Polars runs it, collected with common-subexpression
elimination off, `polars-exec-cse-hoist`). Snowflake follows its private facts.
Polars's masking excludes a branch under `group_by().agg` and `over()`; an
aggregate's `FILTER` and a window's argument are tested in
`tests/test_and_or_engines.py`.

Interim limits, until step D50-d (a gate for 1.0):

- Only the top three levels of a nest of `AND` and `OR` are lifted
  (`Parse.liftLevels`; a connective's level is one more than the lifted
  ones enclosing it). Below that a filter's chains are bound (D50-d, 2026-11-20,
  `Rel.guardedFilter`), and elsewhere the connective is the eager `AND` or `OR`: a
  guard there does not protect the next operand, so the guarded operation is
  reported as an inferred precondition, as before D50. The cap exists because a
  lift nested in a lift multiplies the size: with a guarded leaf, depth 3 of
  alternating connectives measured 29 times the eager plan's characters, and
  depth 4 took 5,171 s in the checker. Since the lift has the eager value
  wherever the eager reading returns (`Expr.andLift_refines`), a plan proved
  under the cap stays proved when D50-d lifts the lower levels.
  Dated 2026-12-13: D50-d binds a filter's condition without a subquery, and a
  projection without a subquery or a window function. Elsewhere the cap stays, and the
  maintainer approved it as a stated limit for `JOIN … ON` conditions and
  lambda bodies (2026-11-19), and for a filter whose condition holds a subquery, a
  projection with a window function, and an aggregate's expressions (2026-12-13). A
  projection that holds a subquery is capped today, and binding it is 1.0 work (the
  maintainer, 2026-12-13).
- The analysis proves zero and null guards (`x <> c`, `0 <= c < x`). A pattern
  guard before a string cast (`s LIKE '1%' AND CAST(s AS BIGINT) > 1`) runs
  correctly on the engines, but stays an inferred precondition.

Step D50-e (#3686, 2026-12-12) proves a range guard before a cast,
`x BETWEEN a AND b AND CAST(x AS BIGINT) > 1`. The analysis reads the chain's
`p IS NULL OR p` through `Expr.refineNF` (`Contracts/Refine.lean`): where `p` is
not FALSE, both operands of an `AND` in it are not FALSE, and a comparison of a
column with a number is TRUE, or NULL, which leaves the column NULL or no number
of that kind. So the column is NULL or in the range where the cast runs.
`Expr.refine_sound` covers it; the reference does not change.

Why: the eager reading made the commonest guard in SQL unprovable, and the
engines that short-circuit give the value the user meant.

The lift is the chain `Expr.andLift`, in place of the `Expr.guardBy` shape first
approved (2026-11-18); the plain operands are found by `Expr.plain`.

Recomputes sinks: no. The reference's values do not change: a plan that raises on no row
computes what it did, and a lifted guard only removes a raise.

### D52. A source mark carries a construct's band

Decided 2026-11-19 (#1608 12d-4, ruling 85): approved by the theory advisor.

`UnFn.approx k` is the identity in `Rel.eval` under every profile. It records
that the source a plan was lifted from computes this value with a construct
of its own, and that the construct's value lies within `k · 2⁻⁵³`, relatively,
of the plan's. `Rel.Allowed` and the options do not change, and no profile
reads the mark. The checker's tolerance analysis reads it (`Epsilon.exprEps`):
over an exact argument, the band over the argument's range. The reference's
values do not move. Substrait carries it as sverify's own function
`sverify_approx(x, k)` with `k` a literal; every engine's lowering erases it,
so the written SQL is unchanged.

The first construct is DuckDB's `avg` of integers under `semantics="duckdb"`,
a set of doubles around the plan's value (`DuckAgg.Allowed`, `duckdb-avg-int`).
The lift marks that entry's finish with `DuckAgg.nearRel`, the band
`DuckAgg.avgBigint_nearRel` proves (`DuckAgg.mark`).

Why the core: a tier-1 engine's SQL returns one of several doubles where the
lifted plan can state one. The mark is what lets the checker bound the
others. It names no engine.

2026-11-19 (ruling 104): a plan that carries a mark is proved only where every
decision that reads a marked value has one outcome over the band and every
output column that reads one has a bound in the report, and keys. Elsewhere the report
carries an error issue (`source_threshold`, `EngineRobust.sourceIssues`).

Recomputes sinks: no. The reference's values do not move, and a mark only
narrows what is proved.

2026-12-12 (ruling 432): over an argument an engine computes within `x` of the
reference's, the mark's bound is `x + k · 2⁻⁵³ · (m + x) + 2⁻¹⁰⁷⁴`, `m` the argument's
magnitude (`rule_mark`). The rule tests no engine. Recomputes sinks: no.

### D53. A timestamp with the time zone UTC is an instant

Decided 2026-11-19 (theory advisor).

A timestamp with the time zone UTC is an instant. `Kind.timeTz` holds
microseconds since 1970-01-01 00:00 UTC, the value the naive kind holds. The
reference computes with an instant wherever no zone is read: comparison with
another instant, `IS [NOT] DISTINCT FROM`, ordering, `MIN`, `MAX`, `COUNT`,
`DISTINCT`, grouping, join keys, window keys, and `CASE`, `COALESCE` and
`NULLIF` among instants. Everything that reads a calendar field of an instant
is refused (opened for the Ibis frontend at UTC by [D69](#d69-a-calendar-function-of-a-utc-instant-in-ibis-reads-its-utc-wall-clock)) and names [#1725](https://github.com/AlexanderNenninger/sverify/issues/1725):
arithmetic with intervals, the difference of two instants, `date_trunc`,
`extract`, a cast to a date or a string. A comparison of an instant with a
naive timestamp is refused. Zones other than UTC are refused. The conversion is
a function of the core that returns its argument; nothing else in `Rel.eval` and
`Rel.Allowed` changes.

Read in two steps. Step 1 read an instant column, computed with it and wrote it
back as an instant (Arrow `timestamp[us, tz=UTC]`, Delta `timestamp`). Step 2
adds the conversion between an instant and a naive timestamp at UTC
(`UnFn.atUtc`: `x AT TIME ZONE 'UTC'` in SQL, the cast between `timestamp('UTC')`
and `timestamp` in Ibis) and instant literals: a literal is an instant when its
text or Python value carries an explicit offset, which is folded to UTC
microseconds; it is the conversion of a timestamp literal, so it has the kind of
every other instant expression. A literal without an offset reads the session
zone and is refused; so are DuckDB's `CAST(tstz AS TIMESTAMP)`, `tstz::DATE` and
`CAST(ts AS TIMESTAMPTZ)`, and a comparison, `IN`, `COALESCE`, `CASE` or set
operation that mixes an instant with a naive timestamp, which DuckDB brings to
the session's zone. The Ibis frontend refuses a mix too, and an explicit Ibis
cast between the two kinds is the conversion.

No option and no profile entry: the operations above read no zone, so the
engines agree on them under every session zone
([duckdb-time-zones](../engines/duckdb/facts/duckdb-time-zones.json),
[polars-datetime-zone](../engines/polars/facts/polars-datetime-zone.json),
[spark-time-zones](../engines/spark/facts/spark-time-zones.json)). DuckDB and
Polars have a map for the instant, and a fact for each spelling of the conversion
([duckdb-instant-conversion](../engines/duckdb/facts/duckdb-instant-conversion.json),
[polars-instant-conversion](../engines/polars/facts/polars-instant-conversion.json));
Spark and Snowflake refuse it and name the issue.

Recomputes sinks: no

Why: a Delta `timestamp` is an instant, and read as the naive kind it would
return `timestamp_ntz` columns and let calendar functions run unstated, which a
later kind would change. A refusal lifted later is a minor change, a corrected
rule a major one. D53 gives a meaning to plans that had none, so no stored node
changes its meaning.

### D54. The lift refines the dialect

Decided 2026-11-19 (theory advisor, ruling 105; #1484).

Under `semantics="reference"`, a SQL text in dialect X lifts to a plan with
this property: wherever the reference gives a value, X running the same text
natively gives that value, up to the classes D47 leaves open and the band a
source mark carries (D52). Where the reference raises, X may give a value, NaN or
an infinity, and the inferred preconditions name those inputs. A construct that
cannot meet this is refused by the lift, with a hint that names spellings
that do. A construct whose two readings differ only on a named degenerate input
class may be a listed exception, shown in the report.

The text of a SQL query reads as DuckDB's under both semantics (`/`, `//`, NULL
order, `replace`); the semantics is what the functions do. The two profiles
differ in five fields. In two the reference raises where DuckDB gives NaN or
`-inf` (`domain_error`, `log_zero`): a raise is visible and the inferred
preconditions guard it. In three the reference gives another value:

| `Profile` field | reference | DuckDB | where | the lift |
|---|---|---|---|---|
| `float_to_int` | truncates | rounds, ties to even | `CAST(double AS integer)` | reads `BIGINT` as DuckDB's (since #322, below); narrower targets refused, with a hint |
| `decimal_to_int` | truncates | rounds, ties away from zero | `CAST(decimal AS integer)` | reads it as DuckDB's (since #322, below) |
| `corr_degenerate` | NULL | NaN | `corr` of one pair or a constant side | lists it |
| `list_contains` | NULL | FALSE (2.0.1) | `list_contains(l, x)` with `x` NULL and `l` empty | lists it, under every semantics |

Amended 2026-11-20 (ruling 106 §2c, #322): the lift reads `CAST(decimal AS integer)` as the
reference's own rescale to scale 0, which rounds half away from zero, and the exact cast.
The field `decimal_to_int` left `Profile`: the two semantics read the cast alike.

Amended 2026-11-21 (ruling 239, D55, #322): the lift reads `CAST(double AS BIGINT)`, under both
semantics, as `ftoi (froundEven x)`, in Substrait `cast(round(x, rounding: TIE_TO_EVEN))`.
The field `float_to_int` left `Profile` too. Narrower integer targets stay refused until their
probe.

R9 stays the reference's rule: the model's cast of a double or decimal truncates,
and the Ibis frontend's cast means that. DuckDB SQL's `CAST` is DuckDB's cast,
which rounds, so the SQL lift refuses it under the reference until #322 gives
the model a rounding cast (the user's choice on #1484, 2026-11-19). The hint
for a double names the spellings with one meaning under both semantics,
`CAST(round(x) AS BIGINT)`, `floor` and `ceil` (`round(x, 2)` is not one: it
leaves a fraction); the hint for a decimal points at #322 and names none. `corr` stays a listed exception: the
readings differ only on one pair or a constant side (ST-3), and refusing it
would refuse every `corr`. `Report.dialect_differences` shows it with the
construct, where it is, both readings, an example and the spellings.

Amended 2026-11-29 by [D76](#d76-the-reference-raises-where-a-zeros-member-decides-the-result)
(U-2026-11-29-d76-division-nonzero, ruling 306): under `semantics="duckdb"` the lift's promise
reads as the default's, DuckDB's value wherever the reference gives one. A double `/` by a zero
requires a nonzero divisor there too (`DuckFn.excepted`), where DuckDB gives `±∞`.

Since 2026-11-20 (#2045, ruling 198) `list_contains` is a second listed
exception: DuckDB 2.0.1 gives FALSE for `list_contains([], NULL)` where 2.0.0
and the reference give NULL, and only for the empty list (`duckdb-list-contains-null`).
A verified plan runs the reference's NULL at both versions, because the DuckDB writer
guards the needle; SQL run natively on 2.0.1 gives FALSE, so the report lists the
construct unless its needle is a literal, under `semantics="reference"` and `"duckdb"` alike.

L is a rule for frontends. It changes nothing in `Rel.eval`, `Rel.Allowed` or
`Profile.reference`, and the verdict gains no value: the list says what the
proof covers, and proved stays proved. An Ibis transformation lists nothing, and
a SQL query with `semantics="duckdb"` lists only `list_contains` and the order of lists (2026-11-20; amended 2026-11-21: `list_null_order`, ordering comparisons of lists, whose NULL elements DuckDB orders last, ruling 232, [#2163](https://github.com/AlexanderNenninger/sverify/issues/2163); amended 2026-12-26: under `semantics="duckdb"` such a comparison is also unproved, ruling 575, [#5628](https://github.com/AlexanderNenninger/sverify/issues/5628)). `semantics="reference"` stays the
default for raw SQL ("verify two paths" and "portable everywhere" keep it).

Since 2026-11-21 (#2008, ruling 243) the lift reads the scalar functions it
proves under `semantics="reference"` from the generated `liftReference` table,
and `liftReference_refines_duckdb` (`DuckDB/LiftRefines.lean`) proves L for
each of its entries: where the template gives a value, DuckDB's function gives
the same.

Recomputes sinks: no

Why: a proof is about the plan the lift writes. A user reads it as a statement
about the SQL they wrote, so where the plan's value differs from the text's
the report says so. A refusal lifted later is a minor change, a changed value a
major one (D17), so the casts are refused before a release and `corr` is listed.

### D56. Decimal `+` and `-` check each operand at the result's scale

Decided 2026-11-19 (theory advisor, ruling 131; the user, #1484: "If DDB can't
run the behavior, we should disallow it").

Decimal `+` and `-` across scales bring each operand to the result type
`DECIMAL(p, s)` before they add. An operand whose rescaled value has more than
`p` digits raises an overflow, also where the exact result would fit. Only an
operand with `pᵢ + (s − sᵢ) > 38` can raise so, and the check is written for
those operands only: `Parse.decimalCall` wraps them in `UnFn.decimal 38 s`, the
checked rescale that `CASE`, `COALESCE` and `GREATEST` use. DuckDB casts both
operands to the result type (fact `duckdb-decimal-addsub-operand-cast`). The
raise is an overflow that a declared range guards: the inferred precondition is
`|a| < 10^(38 − s)`. Substrait leaves the operand's rescale open ([ST-18](upstream/bugs/ST-18.json)).

`×` has no such cast: its result scale is `s₁ + s₂`.

An integer literal counts at its own digits ([D79](#d79-an-integer-literal-counts-at-its-own-digits-in-decimal-arithmetic)), so `1 - d` checks neither operand.

Recomputes sinks: no

Why: DuckDB raises on a cancelling sum such as `DECIMAL(38,0) + DECIMAL(38,10)`
at `10^28`, so a plan the reference accepted there would return a value that
DuckDB cannot run. A raise the preconditions name is visible; a value the
engine does not give is not.

### D57. A double's `abs` clears the sign

Decided 2026-11-19 (theory advisor, ruling 133).

`abs(x)` of a double is IEEE's: it clears the sign, so `abs(-0.0)` is `+0.0`. A
code below zero (a negative number or `-∞`) is negated, a zero of either sign
is `0.0`, and NaN and `NULL` stay as they are (`Expr.absOf`). The parser reads
`abs` of a double as that expression, and the writers write it back as the
engine's native `abs`.

Before, the reference negated only the codes below zero, so `abs(-0.0)` kept
its sign. What changes for a plan: a `-0.0` argument now gives `+0.0`. The
default observation (`zeros="canon"`) does not tell the two apart; an observation
that keeps the sign of a zero does.

Recomputes sinks: yes

Why: DuckDB, Polars and Spark all clear the sign natively
([`duckdb-float-signs`](../engines/duckdb/facts/duckdb-float-signs.json),
[`polars-abs-zero`](../engines/polars/facts/polars-abs-zero.json),
[`spark-zero-sign`](../engines/spark/facts/spark-zero-sign.json)), so the reference's
value is each engine's own and the writers need no shim.

### D58. A timestamp's delta counts the unit boundaries crossed

Decided 2026-11-19 (theory advisor, ruling 137).

`a.delta(b, unit)` is `idx(a) - idx(b)`, an `int64`, where `idx(t)` is the
floor of `t`'s microseconds divided by the unit's microseconds, for
`microsecond`, `millisecond`, `second`, `minute`, `hour` and `day`. The floor
puts a value before 1970 where `date_trunc` puts it. Two timestamps 1 µs apart
across a boundary differ by 1; two almost a unit apart inside one unit differ
by 0. NULL in gives NULL out, and nothing raises beyond the timestamps' own
range (D32).

DuckDB's `date_diff(part, start, end)` counts the same way with its arguments
the other way round. The Ibis frontend writes the delta from existing
functions: each side floored with `date_bin` from the epoch, the difference
divided by the unit's microseconds, so Lean's model has no new function.

`week`, `month`, `quarter`, `year` and `nanosecond` are refused until facts pin
each engine's boundary (month, quarter and year are the next step).

The delta of dates and times follows the same rule and is refused until built,
and a time-zone-aware timestamp's delta is refused.

Recomputes sinks: no

Why: DuckDB is the default oracle ([`duckdb-timestamp-date-diff`](../engines/duckdb/facts/duckdb-timestamp-date-diff.json))
and Ibis documents the delta as the number of unit boundaries crossed
([`TimestampValue.delta`](https://ibis-project.org/reference/expression-timestamps#ibis.expr.types.temporal.TimestampValue.delta)). The refused units are those where engines place the
boundary differently.

### D55. A SQL cast of a double to an integer rounds half to even, as a composition

Decided 2026-11-19 (theory advisor, ruling 106; [#322](https://github.com/AlexanderNenninger/sverify/issues/322)).

- `fp.round` accepts `rounding: TIE_TO_EVEN` at zero digits: IEEE 754's
  roundToIntegralTiesToEven on the magnitude (`onMag evenMag evenMag`,
  `core/Sverify/Core/Rounding.lean`). The default stays `TIE_AWAY_FROM_ZERO`, so no plan
  accepted before changes its result. `round(x, d)` with `d ≠ 0` and `TIE_TO_EVEN`
  stays refused.
- The zero sign follows `round_zero_sign`. `-0.0` and `0.0` are one class, and the cast
  reads one zero (D31).
- NaN and `±∞` pass through the `round` and raise at the cast.
- `float_to_int` remains an engine's native-cast option that no evaluator reads. The lift
  reads the dialect's value to choose the composition.
- A SQL cast of a double to `BIGINT` means `ftoi (froundEven x)`, in Substrait
  `cast(round(x, rounding: TIE_TO_EVEN))`, and of a decimal the rescale to scale 0 then
  the cast, under D54. The reference's own `cast` and Ibis are unchanged (R9, truncation).
  Narrower integer targets stay refused until their probe.
- The value comes from IEEE 754 and Substrait's own option name, from no engine's facts,
  so D49's mark does not apply.

The decimal part is in [#1959](https://github.com/AlexanderNenninger/sverify/pull/1959). The double part landed with
[#322](https://github.com/AlexanderNenninger/sverify/issues/322).

Recomputes sinks: no

Why: after the `round` the cast's argument is integral, and every value of
`float_to_int` gives the same integer on an integral double. So the pair means one thing
under every profile, and the cast carries no rounding attribute.

### D59. String to timestamp is strict and raises on a mismatch

Decided 2026-11-19 (theory advisor, ruling 137).

- The format is a literal. A column-valued format is refused.
- Directives: `%Y` (4 digits), `%m %d %H %M %S` (2 digits each), `%f` (6 digits), `%j`
  (3 digits), `%%`. Fixed width, ASCII digits, no sign, no padding variants.
- Literal text matches exactly. No whitespace is skipped, at the ends or inside. The
  whole string is consumed.
- A date is required, as `%Y %m %d` or as `%Y %j`. Time parts are optional and default
  to 0. No directive occurs twice; `%j` with `%m` or `%d` is refused.
- Any other directive, and any time-zone directive, is refused at verify time.
- Values: year 0001 to 9999, proleptic Gregorian validity (Feb 30 fails), hour 0 to 23,
  minute and second 0 to 59 (no second 60), `%j` 001 to 366 and valid for the year.
- A string outside this language raises a domain error, the same class as a failed
  string cast: one listed raise, guardable with a regular-expression match first. NULL
  in, NULL out.

A lowering runs the native parser alone only where facts show the engine accepts
exactly this language for the format. Otherwise the writer guards with a native
regular-expression match of the reference's language before the parse, and turns an
engine's NULL into the raise. A lenient `try_strptime` is not that guard: it accepts
strings the reference rejects. The reference's raise set grows by this one entry. The
refusals (other directives, non-literal formats) are lifted later without a new
decision when facts allow.

Tracked in [#347](https://github.com/AlexanderNenninger/sverify/issues/347).

Recomputes sinks: no

Why: a strict language with one guardable raise is small enough for each engine's fact
to settle whether its native parser accepts exactly it, and a native regular-expression
guard covers an engine whose parser accepts more.

### D62. `%` of decimals is the truncated remainder at the common scale

Decided 2026-11-20 (theory advisor, rulings 181 and 188; [#1941](https://github.com/AlexanderNenninger/sverify/issues/1941)).

`a % b` on decimals is the truncated remainder of the two values at scale
`max(s₁, s₂)`: it takes the dividend's sign, its type is
`DECIMAL(min(p₁ − s₁, p₂ − s₂) + max(s₁, s₂), max(s₁, s₂))`, a NULL operand gives
NULL, and a zero divisor raises (`Issue.divByZero`, as integer `%`). The core computes
on the unscaled integers at one common scale, as for `+`, `-` and `*`; the function has
a group of its own, `dec.mod`. Decimal `%` is refused
where `max(p₁ − s₁, p₂ − s₂) + max(s₁, s₂) > 38`: an operand would need more than 38
digits at the common scale. The refusal reads the types, and a cast of an operand to a
narrower type guards it. D56's operand check does not apply.

The engines' facts are in [#1951](https://github.com/AlexanderNenninger/sverify/pull/1951). Implemented in
[#1941](https://github.com/AlexanderNenninger/sverify/issues/1941) as `BinFn.dmod`, on DuckDB (natively, cast to the
reference's type), Spark (natively) and Polars (`int_mod_trunc` on the unscaled values; its own floored remainder under
`semantics="polars"`), and in the DuckDB SQL lift, which widens the remainder to DuckDB's type.

Recomputes sinks: no

Why: it lifts a recorded refusal (`dec.div`, until #27) for `modulus`, with the type
rule of Substrait's YAML, whose borrow branch never applies here.

### D67. Opaque columns: a kind with no operations

Decided 2026-11-20 (theory advisor, ruling 187; [#1958](https://github.com/AlexanderNenninger/sverify/issues/1958), [#1918](https://github.com/AlexanderNenninger/sverify/issues/1918)).

A column of a type the frontend does not model is an opaque column: a kind,
`Kind.opaque`, and no new value. What the model holds for it is an injective image of
the engine's value. The kind checker refuses every use but carrying it: an opaque
argument to any function, measure or window function, a branch of `if_then` or
`coalesce`, a cast either way, a sort, grouping, partition or order key, and DISTINCT
and the set operations that compare rows. `IS NULL` and `IS NOT NULL` are admitted. A
column whose type contains an unmodelled type is opaque as a whole. There is no
literal and no cast. Each lowering writes a plain column reference, and the report gives
the column's declared type and nullability and nothing else. The reference
evaluator refuses an opaque column. An engine carries a type only where its fact shows
the value unchanged through project, filter, join, sort, union all and limit; otherwise
its route refuses the column. `Rel.eval` and
`Rel.Allowed` do not change.

Implemented for binary and map columns on DuckDB, Polars and Spark ([#1958](https://github.com/AlexanderNenninger/sverify/issues/1958); facts `duckdb-opaque-carry`, `polars-opaque-carry`, `spark-opaque-carry`). The Ibis producer refuses the other unread types (UUID, user-defined) until their facts are recorded; a plan from another producer reads them as opaque.

Recomputes sinks: no

Why: a well-kinded plan reads nothing from an opaque column, so no result depends on
which image, and equality of two outputs in the model is equality of the engines'
values. The law is that a plan commutes with every injective renaming of that sort. It
lifts a refusal: sverify carries such a column and states nothing about its content.

Amended (2026-12-13, ruling 438; [#3906](https://github.com/AlexanderNenninger/sverify/issues/3906)):
where the store's merge plan is refused, the store adds a view's weighted states up
outside any plan, and compares an opaque column's carried values for sameness. That
states nothing about the column's content: the view's plan never compares it, so the
state holds the plan's rows and counts as long as the engine gives the same carried
value for the same row each time, which the carry facts show for binary. An opaque
column as a grouping key of a plan stays refused. Recomputes sinks: no.

### D69. A calendar function of a UTC instant in Ibis reads its UTC wall clock

Decided 2026-11-20 (theory advisor, ruling 193; [#1725](https://github.com/AlexanderNenninger/sverify/issues/1725)).
It opens what D53 left as a later decision.

A function of a `timestamp('UTC')` expression whose Ibis result type is not an
instant (a date, a time of day, an integer part, a string of the supported
`strftime` directives, or the naive timestamp of `truncate` and `bucket`) means
that function of the instant's UTC wall clock: `f (atUtc false x)`. The Ibis
producer writes the conversion into the plan; the parser keeps refusing a
calendar function of an instant, so a plan states its zone or is refused. The
core, the options and the profiles are unchanged. Arithmetic with intervals, the
difference of two instants, a cast to a string, zones other than UTC and the SQL
spellings that follow DuckDB's session zone stay refused (D53, D54). Facts:
[duckdb-instant-conversion](../engines/duckdb/facts/duckdb-instant-conversion.json),
[polars-instant-conversion](../engines/polars/facts/polars-instant-conversion.json),
[duckdb-time-zones](../engines/duckdb/facts/duckdb-time-zones.json). Spark and
Snowflake refuse the conversion and name the issue.

Tracked in [#1725](https://github.com/AlexanderNenninger/sverify/issues/1725).

Recomputes sinks: no. A refusal is lifted; no accepted plan changes its meaning.

Why: in Ibis the zone is in the column's type, so the plan can state it; in DuckDB SQL
it is in the session, which sverify never reads. With the conversion in the plan,
`t.ts.truncate('D')` is the same plan as `t.ts.cast('timestamp').truncate('D')`: one
meaning, proved once.

### D70. Engine versions: probed, in range, out of range

Decided 2026-11-20 (theory advisor, ruling 198 and its addendum, on [#2045](https://github.com/AlexanderNenninger/sverify/issues/2045);
ruling 200 states the third paragraph's first sentence). Amends D14.
The maintainer chose the minor range and one probed minor per engine at 1.0
(2026-11-20): DuckDB 2.0.x, Polars 2.1.x, Spark 4.3.x.

Amended 2026-11-30 by [F332](ledger.md#f332): Polars's probed minor is 2.2.x.
The profile describes 2.2 alone, and the 2.1 facts stay as history.

An engine profile states the versions its facts were probed at and one range around
them: the minor releases that hold a probed version, from the lowest probed patch up.
A profile whose engine has no such releases states its own range. The engine
package's dependency bound is that range.

A run that claims a guarantee on a probed version claims it in full. On an unprobed
version inside the range it warns, and the route records the version: the proof
stands, and the engine step assumes that this version computes what the probed one
does. Outside the range the run is refused until the probes are re-run.
`unverified=True` runs it anyway and claims nothing.

No guarantee of a verified run rests on an engine raising. A verified run is one whose
verdict is `PROVED` or `PROVED_WITH_CHECKS`. An input the proof excludes
is excluded by a proved precondition or by a check whose verdict is a value the engine
returns. A version that raises on fewer inputs changes no verified run, and one that
raises on more stops a run with the engine's error.

At 1.0 a profile holds no row indexed by version. When a probed version changes a
value that a lowering, a shim or a check reads, the lowering is rewritten to read the
engine only where the versions in range agree, where one native expression does it.
Otherwise the profile moves to the new version and the range's floor moves with it. A
change on the error side supersedes its fact and keeps both versions.

The guard and the bounds are tracked in [#2052](https://github.com/AlexanderNenninger/sverify/issues/2052).

Recomputes sinks: no

Why: D14 refused only another major, and a patch release changed a native value
(`list_contains([], NULL)` at DuckDB 2.0.1, [#2045](https://github.com/AlexanderNenninger/sverify/issues/2045)). An unprobed patch
warns and an unprobed minor is refused.

### D71. `power` is strict in both arguments

Decided 2026-11-20 (the maintainer, on the theory advisor's recommendation,
ruling 209; [#2081](https://github.com/AlexanderNenninger/sverify/issues/2081)).

`power(x, y)` is `NULL` where `x` or `y` is `NULL`. The parser, the SQL plan
reader and the Polars engine fold nothing: `power(x, 0)` evaluates `x`, and it
is 1 for every `x` that is not `NULL`, integer or double, NaN and `±∞` included
([D40](#d40-power1--is-cs-pow)'s `pow`). A literal exponent and a column that
holds the same value give the same result.

Before, a literal exponent `0` or `0.0` made the call the constant 1, also for
a `NULL` base, in three places. What changes for a plan: at a `NULL` base with
a literal zero exponent the value is `NULL` where it was 1, and a proof that
`power(x, 0)` is not `NULL` needs `x` not `NULL`. Spark's writer refuses a
double `power(x, 0.0)` with the other double powers, where the fold wrote the
literal. For a base that is not `NULL` nothing moves.

Recomputes sinks: yes

Why: DuckDB, Polars and Spark give `NULL` for a `NULL` base with a zero
exponent ([duckdb-int-pow](../engines/duckdb/facts/duckdb-int-pow.json),
[polars-int-pow-exponent](../engines/polars/facts/polars-int-pow-exponent.json),
[spark-int-pow](../engines/spark/facts/spark-int-pow.json)), so 1 was a value
sverify reached only by rewriting the plan. The fold also dropped `x`, and with
it an error inside `x`, and under `semantics="duckdb"` it claimed 1 where
DuckDB's own SQL gives `NULL` ([D54](#d54-the-lift-refines-the-dialect)).

### D72. Decimal text

Decided 2026-11-21 (theory advisor, rulings 244 and 245; [#346](https://github.com/AlexanderNenninger/sverify/issues/346)).

`CAST(x AS VARCHAR)` of a `DECIMAL(p, s)` is the text of its exact value: `-` for a
negative value, the integer part with at least one digit, then `.` and exactly `s`
digits, none for `s = 0` (`10.50`, `-0.05`, `0.00`, `12`, `0.500`). It is total: no
rounding, no overflow. `UnFn.dtext` computes it on the unscaled integer and the
scale (`decText`), and `UnFn.dtextFull` is the same function for a `DECIMAL(p, p)`
(`UnFn.apply_dtextFull`). Constants fold through the same definition, except a
`DECIMAL(p, p)`, which stays a call.

DuckDB prints a `DECIMAL(p, p)` without its integer part (`.500`); Polars and Spark
print `0.500`
([duckdb-cast-decimal-timestamp-text](../engines/duckdb/facts/duckdb-cast-decimal-timestamp-text.json),
[polars-cast-decimal-timestamp-text](../engines/polars/facts/polars-cast-decimal-timestamp-text.json),
[spark-cast-string](../engines/spark/facts/spark-cast-string.json)). The reference takes the common text and adds no option.
DuckDB's only lowering of `dtextFull` is the template that widens the decimal by one digit of
precision first (`dwiden`, `Lowering.dtextFullTemplate`); no plan puts a
`DECIMAL(p, p)` into DuckDB's own text cast, so `Profile.duckdb` states nothing false. At
`DECIMAL(38, 38)` there is no wider type: `verify` refuses the plan on DuckDB, naming the cast
to `DECIMAL(38, 37)`. The SQL lift refuses `CAST(DECIMAL(p, p) AS VARCHAR)` under both
semantics, naming the cast to `DECIMAL(p + 1, p)`
([D54](#d54-the-lift-refines-the-dialect)). A `decimal_text` option waits until someone needs
`semantics="duckdb"` to state DuckDB's native text for `DECIMAL(p, p)` (After 1.0).

Timestamp text stays refused at 1.0: DuckDB and Spark trim trailing zeros of the fraction and
Polars prints six digits, and the shim's value moves with the nanosecond work of
[D61](#d61-timestamp-precisions). The refusal names `strftime` with an explicit format.

Recomputes sinks: no

Why: every tier-1 engine prints the scale's digits, so a decimal's text is a reference value
and an exact one: composing it from integer parts overflows past 18 digits and loses the sign
of `-0.05`. A refusal at plan read would put DuckDB's one quirk into the reference for every
engine.

### D61. Timestamp precisions

Decided 2026-11-19 (theory advisor, ruling 142; #323).

The reference's timestamps count microseconds (`Kind.time`, `Kind.timeTz`) or
nanoseconds (`Kind.timeNs`, `Kind.timeTzNs`). Seconds and milliseconds are
encodings of a source or a sink: a scan reads them as microseconds, exactly. A
cast to a coarser precision floors on the timeline: to seconds or milliseconds
it is `date_trunc` to that unit, and its result is a microsecond timestamp; from
nanoseconds it is the floor of the count divided by 1000. A cast from
microseconds to nanoseconds multiplies by 1000 and raises `overflow` when the
result leaves 64 bits. Calendar functions take microsecond timestamps. A
microsecond and a nanosecond timestamp meet only through a written cast.

Where it stands: the second and millisecond reads, the narrowing cast and the
refusals are built (#323, PR a). The nanosecond kinds are built for reading
(#323): a column is read, compared with its own kind, used as a key, counted
and its `MIN` and `MAX` taken, and Spark refuses it. The casts between
microseconds and nanoseconds wait until after 1.0 (maintainer, ruling 237);
until then the two kinds never meet. A nanosecond column that is read is taken
to lie in the calendar of D32, not in the 64 bits of its count, which end in
1677 and 2262: a source may hold other years (ruling 684 B2, #6861).

Recomputes sinks: no

Amended 2026-11-29, a factual correction that changes no ruling: DuckDB's
narrowing casts round to the nearest unit, ties away from the epoch; they do not
truncate toward zero, as the rationale first said
([duckdb-ts-narrow-rounds](../engines/duckdb/facts/duckdb-ts-narrow-rounds.json)).
The reference still floors.

Why: a `timestamp[ms]` value and the microsecond timestamp of the same instant
are equal on every engine, so they are one value of the reference, and nothing
in the model rests on a column being a multiple of 1000. The engines narrow
differently (DuckDB's narrowing casts round to the nearest unit, ties away from
the epoch, Polars floors), so the reference picks the floor, which is `date_trunc`
([duckdb-ts-narrow-rounds](../engines/duckdb/facts/duckdb-ts-narrow-rounds.json),
[polars-ts-narrow-floor](../engines/polars/facts/polars-ts-narrow-floor.json),
[polars-ts-units-compare-coarse](../engines/polars/facts/polars-ts-units-compare-coarse.json),
[polars-ts-widen-wraps](../engines/polars/facts/polars-ts-widen-wraps.json),
[duckdb-ts-us-to-ns-range](../engines/duckdb/facts/duckdb-ts-us-to-ns-range.json),
[polars-ts-us-to-ns-range](../engines/polars/facts/polars-ts-us-to-ns-range.json)).
Nanoseconds get kinds of their own so that every `.time` pattern keeps meaning
microseconds, and a function that does not name the new kinds refuses them.

### D73. Every in-tree dialect's SQL means what its engine's profile computes

Decided 2026-11-28 (theory advisor, ruling 288, on the maintainer's ruling of the same day that
Spark SQL input is 1.0; [#866](https://github.com/AlexanderNenninger/sverify/issues/866)).
Amends [D54](#d54-the-lift-refines-the-dialect).

D54 holds for every SQL dialect sverify reads in its own tree, with no decision per dialect: a
dialect's lifted SQL means what that engine's profile computes, at the profile's probed version
and settings, and under `semantics="portable"` the lift refines it as D54 says. Spark SQL is the
second instance, read under every setting of the Spark profile (`SETTINGS`, `SPARK_CONF`),
ANSI mode among them; any other setting is refused, with no option.

D54's rounding-cast clause is DuckDB's and does not carry over. Each construct's lift follows
its own dialect's fact: Spark's `CAST(double AS INT)` truncates and raises under ANSI
([spark-cast-double-to-int](../engines/spark/facts/spark-cast-double-to-int.json)), which is the
reference's cast. Where a dialect's value is not the reference's and no exact reference term
gives it, the construct is refused or listed, as D54 says (Spark's `CAST(double AS DECIMAL)`
rounds the double's shortest text, ruling 278).

Recomputes sinks: no

Why: D54's rule names the dialect, not DuckDB, so a second dialect is a second instance of it,
and one entry covers a third.

### D74. The Ibis frontend refines Ibis on DuckDB

Decided 2026-11-28 and 2026-11-29 (theory advisor, rulings 293, 294 and 297, on the lift audit's Ibis fuzz;
[#2702](https://github.com/AlexanderNenninger/sverify/issues/2702),
[#2688](https://github.com/AlexanderNenninger/sverify/issues/2688)). Related:
[D54](#d54-the-lift-refines-the-dialect) and
[D73](#d73-every-in-tree-dialects-sql-means-what-its-engines-profile-computes), the same rule
for a dialect's SQL text.

An Ibis expression lifts to a plan with this property: wherever the reference gives a value,
Ibis's DuckDB backend, at the Ibis and DuckDB versions `uv.lock` pins, running the same
expression gives that value, up to the classes D47 leaves open. Where the reference raises, Ibis on DuckDB may give a value. An operation that cannot meet
this is refused, or is a listed exception that names its decision. A listed exception may also
be an input where Ibis on DuckDB raises and the reference gives a value:

| Operation | Inputs it differs on | Ibis on DuckDB | The frontend | Decision |
| --- | --- | --- | --- | --- |
| A cast of a double or decimal to an integer | a fraction of one half or more in magnitude (`1.2` is `1` on both) | rounds half away from zero (`1.5` is `2`, `-0.5` is `-1`) | truncates (`1.5` is `1`, `-0.5` is `0`) | R9 ([#209](https://github.com/AlexanderNenninger/sverify/issues/209)), D54 |
| Integer `//` | an operand at or past 2⁵³ in magnitude | `CAST(FLOOR(a / b) AS BIGINT)`, a division in doubles: `(10¹⁸ + 1) // 3` is `333333333333333312`, `2⁵³ // (2⁵³ + 1)` is `1` ([IB-5](upstream/bugs/IB-5.json)) | the exact floor (`int.div`): `333333333333333333` and `0` | ruling 294 |
| Decimal `+`, `-` and `*` | an exact result with more digits or decimal places than Ibis's type for it, the operands' highest-precedence type (`ibis.expr.rules.highest_precedence_dtype`): `12.34 * 12.34` at `decimal(15,2)`; or a product of operands of at most 18 digits that needs more than 18 | raises: `ArrowInvalid` at Ibis's own result cast, `Decimal value does not fit in precision p` or `Rescaling Decimal value would cause data loss` ([IB-6](upstream/bugs/IB-6.json)), or DuckDB's `Overflow in multiplication of DECIMAL(18)` ([duckdb-decimal-arith](../engines/duckdb/facts/duckdb-decimal-arith.json)) | the exact result, a product at scale s₁ + s₂ (`152.2756`) | ruling 297 |
| A cast to `timestamp(0)` or `timestamp(3)` | a value with a part finer than the target's unit (an integer of seconds has none): `00:00:00.0005` to `timestamp(3)` | keeps a double's microseconds (`to_timestamp`), and rounds a timestamp or a string to the nearest unit, ties away from the epoch: `00:00:00.001` ([duckdb-ts-narrow-rounds](../engines/duckdb/facts/duckdb-ts-narrow-rounds.json)) | floors on the timeline: `00:00:00` | [D61](#d61-timestamp-precisions), ruling 421 |
| Time `truncate` | every input | raises: DuckDB has no `date_trunc` of a `TIME` ([IB-2](upstream/bugs/IB-2.json)) | the time truncated to the unit: `10:42:07` to `"h"` is `10:00:00` | ruling 425 |
| `date - date`, compared with an interval | every input | raises: the SQL compares a day count with an interval ([IB-15](upstream/bugs/IB-15.json)) | the interval between the dates | ruling 425 |
| Integer `<<` | a negative left operand | raises `Cannot left-shift negative number` ([duckdb-R15-shift-left](../engines/duckdb/facts/duckdb-R15-shift-left.json)) | drops the bits shifted out: `-3 << 1` is `-6` | `shift_range` ([D42](#d42-the-references-value-of-the-options-no-earlier-decision-states)), ruling 425 |
| `corr` | fewer than two pairs, or a side with no spread | NaN | NULL | [D30](#d30-statistical-aggregates-are-correctly-rounded-exact-moments), ruling 295, ruling 425 |
| `sign` of a double | NaN | `0` ([duckdb-sign-nan](../engines/duckdb/facts/duckdb-sign-nan.json)) | NaN | [D47](#d47-raise-value-or-open-where-engines-differ), ruling 425 |
| `argmin`, `argmax` | a NULL `x` at the smallest (largest) `y`, or a group whose `y` are all NULL | `FIRST(x ORDER BY y)`: keeps the NULL `x`, and gives a value for the all-NULL group ([IB-3](upstream/bugs/IB-3.json)) | skips a row with a NULL on either side, as DuckDB's own `arg_min` ([duckdb-arg-min-nulls](../engines/duckdb/facts/duckdb-arg-min-nulls.json)): `7` from rows `(NULL, 1.0)` and `(7, 2.0)`, NULL for the all-NULL group | ruling 425 |
| Integer `+`, `-` and `*` of operands narrower than the type Ibis infers (`int8 + 1` is `int16`) | a result past the operands' width and inside Ibis's type: `127 + 1` at `int8` | raises: DuckDB computes at the operands' width, `Overflow in addition of INT8` ([duckdb-coerce-int-literal-width](../engines/duckdb/facts/duckdb-coerce-int-literal-width.json), [IB-18](upstream/bugs/IB-18.json)) | the exact value, 64 bits in the plan ([F114](ledger.md#f114)): `128` | ruling 465 |
| `epoch_seconds`, read inside an expression | a timestamp with a fractional second: `00:00:00.5` | the SQL's `EPOCH(ts)`, a double with the fraction: `0.5` ([IB-19](upstream/bugs/IB-19.json)) | the integer Ibis declares, truncated toward zero: `0` | ruling 466 |
| A decimal `mean` | a mean with more places than the column: `0`, `0` and `1` at `decimal(10, 2)` | the SQL's `AVG`, a double: compared inside an expression (`mean() > 0.333333` is true), rounded to the column's scale at the result (`0.33`) ([IB-20](upstream/bugs/IB-20.json)) | the exact mean at four more places: `0.333333` | ruling 466 |
| `round(x, d)` of a double, `d` from 1 to 22 | a double product `x · 10^d` that is a tie where the exact product is not: `2.675` at 2 | DuckDB's `round`, which lets the exact product decide: `2.67` ([duckdb-round-digits-3](../engines/duckdb/facts/duckdb-round-digits-3.json)) | the double product rounded half away from zero, on every engine: `2.68` | ruling 467 |
| `typeof` of an expression DuckDB types wider than Ibis | every input: `s.length()` | DuckDB's type of the SQL: `BIGINT` | the type Ibis declares, which the frontend computes at on every engine: `INTEGER` | ruling 467 |
| A decimal combined with a double: `d * f` | a double with more places than the decimal: `0.75 * 0.5` at `decimal(10, 2)` | the double, which `execute` rounds to the decimal Ibis declares: `0.38` ([IB-21](upstream/bugs/IB-21.json)) | the double, `0.375`, which `Report.output` states as `float64` | ruling 467 |
| `corr` with the default `how="sample"` | every input | raises: Ibis's DuckDB compiler implements only `how="pop"` | the correlation, the same number for a sample and a population: `0.5` | ruling 467 |
| An integer cast to an interval: `n.cast("interval('s')")` | a count past 32 bits: `3000000000` | raises: the SQL casts the count to `INTEGER` first ([IB-22](upstream/bugs/IB-22.json)) | the count's interval: `2000-01-01` plus it is `2095-01-24 05:20:00` | ruling 467 |
| `as_timestamp("us")` | every input | raises: Ibis's DuckDB compiler refuses the unit ([IB-23](upstream/bugs/IB-23.json)) | the instant in the reference's own unit ([D61](#d61-timestamp-precisions)): `1700000000123456` is `2023-11-14 22:13:20.123456` | ruling 467 |
| A negative window offset: `rows_window(preceding=3, following=-1)` | every input | raises: the SQL writes `-1 FOLLOWING` ([IB-4](upstream/bugs/IB-4.json)) | the signed offset on the other side, `1 PRECEDING`. `preceding=(3, 1)` runs on both | ruling 467 |
| `+`, `-`, `*` and `%` of integers with a constant like `0.1`, at the result | a decimal whose nearest double pyarrow's cast misses: `4 + 0.1` | the DECIMAL, which `to_pyarrow` casts to `4.1000000000000005` ([IB-27](upstream/bugs/IB-27.json)) | the double nearest the DECIMAL: `4.1` | ruling 549 |
| The `mean` of such a number | a mean that rounds differently: 0, 1 and 2 times `0.1` | averages the DECIMAL: `0.09999999999999999` | averages the nearest doubles: `0.1`, up to the engine's summation order ([D35](#d35-engine-summation-orders-are-bounded-sets)) | ruling 549 |
| An operand whose parentheses Ibis's DuckDB SQL leaves out: `~` of an integer before `+`, `-`, `*`, `/` or `%`, and `~` of a `&`, a `\|`, a shift or another `~`; `identical_to` beside a comparison, or of a `&`, a `\|`, a `^`, a `~`, a null test or a comparison with a negated boolean; a negated boolean (`~p`, `notin`) left of `<`, `<=`, `>` or `>=`; `isin`, `notin` and `between` of a condition; `^` of booleans left of another `^` | every input; the values can agree by chance | the value of the SQL as DuckDB reads it: `(~k) % 5` is written `~k % 5` and read as `~(k % 5)`, `-5` for `k = 4`. For `(p ^ q) ^ r`, and for some of the others, an error ([IB-31](upstream/bugs/IB-31.json)) | the value of the expression as built, also where Ibis on DuckDB raises: `0` | ruling 677 |

Integer `//` agrees with Ibis on DuckDB wherever both operands are below 2⁵³ in magnitude: a
quotient that is not an integer is at least `1/|b|` from the nearest integer, which is more than
the division's rounding error. Where Ibis on DuckDB gives a decimal sum, difference or product,
its value is the frontend's (`2.00 * 3.00` is `6.00` on both). `tests/test_ibis_vs_duckdb.py`
tests the statement with random expressions over tables with NULLs and edge values. They leave
out rows 1 and 2 and generate no cast to a timestamp (row 4). They skip a case where Ibis on
DuckDB raises only when the reference raises too, when the expression holds a decimal `+`,
`-` or `*` and the message is one of row 3's. They skip row 11 only when the expression holds
an integer `+`, `-` or `*` of an operand narrower than its type, and the message is DuckDB's
overflow below 64 bits. Tests of their own take `//` at
2⁵³ − 1, 2⁵³ and 2⁵³ + 1 on each side, and decimals within Ibis's type, past it, and at
products of 18 and 19 digits; `tests/test_timestamp_precisions.py` asserts both values of row
4, from a double, a timestamp and a string. `test_ibis_vs_duckdb.py` compares doubles rounded to six decimal places, with one zero and one NaN (`round(float(v), 6) + 0.0`), so the statement is
tested at that precision.

The text of a decimal shows its places, so it is refused where Ibis's SQL computes the number at another
type than the plan: a `sign` ([IB-30](upstream/bugs/IB-30.json)), a `mean` ([IB-20](upstream/bugs/IB-20.json)),
a constant without a type of its own ([IB-25](upstream/bugs/IB-25.json)) and a clip to a bound with more
places than the column ([#6774](https://github.com/AlexanderNenninger/sverify/issues/6774)).
`tests/test_ibis_decimal_texts.py` tests it.

`isnan()` of NULL is NULL, the reference's `is_nan`, in plans and in contracts. A filter on
`~x.isnan()` drops the NULL rows. On a column that may be NULL, a `requires` of `~_.v.isnan()`
rejects the NULL rows, and an `ensures` of it is not proved. Written
`(~_.v.isnan()).fill_null(True)`, it lets a NULL pass. Where the schema says
NOT NULL, `~_.v.isnan()` stays as it is. `find_in_set` of NULL is NULL.

Amended 2026-12-12 (ruling 421, [#3827](https://github.com/AlexanderNenninger/sverify/issues/3827)):
row 4. Refusing the cast is declined: `cast("timestamp(3)")` is an ordinary Ibis
spelling, and the values differ only below the target's unit. The SQL lift still refuses the
same cast, since lifted SQL means its engine's value (D54, D73). A test that leaves the Ibis
oracle out names its row of this table, in the differential fuzz and outside it.

Amended 2026-12-13 (ruling 425, [#3831](https://github.com/AlexanderNenninger/sverify/issues/3831)):
rows 5 to 10, each from a case the coverage tests' Ibis oracle skipped, and each asserted on
both sides by `tests/test_ibis_d74_rows.py`. `find` from a start takes a non-negative integer
literal: the two differ only at a negative start, to which no decision gives a meaning, so a
negative or computed start is refused. `epoch_seconds` and `find_in_set` need no row: Ibis's
`execute` gives the frontend's values, and only the raw SQL of `epoch_seconds` is a double. Each
case the coverage tests leave the Ibis oracle out of names its row here, its class under D47,
the decision under which the reference raises, or the test that shows agreement.

Amended 2026-12-19 (rulings 465 and 466, [#4342](https://github.com/AlexanderNenninger/sverify/issues/4342),
[#4347](https://github.com/AlexanderNenninger/sverify/issues/4347),
[#4348](https://github.com/AlexanderNenninger/sverify/issues/4348)): rows 11 to 13 share one
cause. Ibis declares a type for each operation, its DuckDB SQL computes the value at another
type, and the frontend follows the declared type. A refusal would remove most integer
arithmetic, a mean compared with a threshold (the shape of TPC-DS Q89, in
`tests/test_aggregate.py`) and `now().epoch_seconds() * qty` (ruling 436's test in
`tests/test_context.py`), so the three are listed. At the result `epoch_seconds` needs no row
(ruling 425); inside an expression it has row 12. `tests/test_ibis_d74_rows.py` asserts each row on both sides, an
input where the two agree, and the remedy that makes them agree: a cast of an operand to the
result type (row 11), the timestamp truncated to seconds (row 12), or the mean cast to
`decimal(p + 4, s + 4)` (row 13). A cast of the mean to its declared type leaves Ibis's SQL
unchanged.

Amended 2026-12-19 (ruling 467, [#4352](https://github.com/AlexanderNenninger/sverify/issues/4352)):
rows 14 to 20. Where Ibis on DuckDB raises for every input and another spelling runs on both
sides, the frontend refuses the spelling and its message names the other: a cast of an integer
to an interval of weeks names `n.as_interval("W")`. Rows 17 and 19 have no other spelling, and
row 18's raise depends on the data, so they are listed. Row 14's DuckDB rounding is what
`semantics="duckdb"` states, and that semantics refuses the digits where DuckDB 2.0.1's
rounding differs from its profile. Row 16 changes no value: `Report.output` states the double
the run returns. Row 20 keeps IB-4's recorded handling, on which two catalogue queries rely
(amendment A). `tests/test_ibis_d74_rows.py` asserts rows 14 to 19 on both sides, and
`tests/test_windows.py` row 20.

Amended 2026-12-25 (ruling 549, [#5616](https://github.com/AlexanderNenninger/sverify/issues/5616)):
rows 21 and 22. Ibis's SQL writes a float constant as a bare `0.1`, a DECIMAL to DuckDB, so its
arithmetic with integers is exact there and in the frontend. The last digit of the double at the
result, and of a `mean`, can differ. `tests/test_ibis_exact_constants.py` asserts both rows on
both sides.

Amended 2026-12-31 (ruling 677, [#6779](https://github.com/AlexanderNenninger/sverify/issues/6779)):
row 23. The meaning of an Ibis expression is its tree, which the frontend computes; the fault is in
the text Ibis writes. Refusing these operands would refuse right rows. Running sverify needs
nothing; to get the same rows from Ibis's own run, put the operand in a call,
`ibis.coalesce(~t.k) % 5`. A `mutate` before it doesn't help, since Ibis merges the two, nor does a
cast to the operand's own type, which Ibis drops. Unary minus and `**` agree. `tests/test_ibis_parentheses.py` asserts each form and
the remedy on both sides, and compares every pair of operations: a pair outside the row that
differs fails it. The random expressions of `test_ibis_vs_duckdb.py` build none of these operands, and
the test asserts that.

A note, not a row: Ibis's SQL drops `include_null=False` from `first` and `last` over a
window, so both Ibis on DuckDB and the frontend keep the NULLs there
([IB-24](upstream/bugs/IB-24.json)). Outside a window both skip them.
`tests/test_ibis_d74_rows.py` asserts both sides, so a fixed Ibis fails the test.

DuckDB is the anchor because it is sverify's default oracle, and Ibis promises no equality
across its own backends. On Polars and Spark sverify runs the verified plan through its own
writers, so the expression means the same on every engine sverify runs.

Recomputes sinks: yes, every stored sink once (as D71); results change only for plans that read
`isnan` or `find_in_set` of a nullable argument.

Why: the frontend's meaning was Ibis's DataFusion SQL, and DataFusion left on 2026-11-09 with no
anchor named in its place. `Rel.eval`, `Rel.Allowed` and `Profile.reference` do not change.

### D75. The reference keeps IEEE's zero under rounding

Decided 2026-11-29 (theory advisor, ruling 298, on
[#2685](https://github.com/AlexanderNenninger/sverify/issues/2685) and
[#2712](https://github.com/AlexanderNenninger/sverify/issues/2712);
[#2796](https://github.com/AlexanderNenninger/sverify/issues/2796)), on the user's words "The
reference only promises one value of an equivalence class. +0.0, -0.0 are one equivalence class."
Related: [D47](#d47-raise-value-or-open-where-engines-differ)'s rule 1 and rule 3, and
[D36](#d36-doubles-have-one-zero-and-one-nan).

`Rel.eval`'s member of the zero class under rounding is IEEE 754's. `round`, `round_even`, `ceil`
and `round(x, d)` keep the sign: a negative value that rounds to zero gives `-0.0`
(`round(-0.4)`, `ceil(-0.4)`, `round(-0.004, 2)`, `round(-4.0, -1)`), and a zero stays as it is.
Below `d = -308`, where `10^|d|` is infinite, every finite input still gives `+0.0`.
`FloatCode.ieeeZero` states it for `round`, `round_even` and `ceil`, and `FloatCode.roundTo` keeps
the zero its division gives.

The promise does not change. `round_zero_sign` stays `ANY`, observed up to `canon`: an engine may
give either zero. It amends the ruling of 2026-11-09 (`eval` gave `+0.0`) and ruling 292's member.
Ruling 292's other parts stand: NaN, `±∞`, the value at the `d < -308` edge, and the fallback to
`x`.

Why this member: it is the one the most engines give natively, DuckDB and Polars (D47's rule 3),
and IEEE 754's. With it the round family runs on DuckDB and Polars as the engines' own calls,
exact under the lowering's `Outcome.Agree`; the templates that only set a zero's sign go.
DuckDB's `round(x, d)` at 1 to 22 digits stays the written formula, which DuckDB 2.0.1's own
call is not ([#2825](https://github.com/AlexanderNenninger/sverify/issues/2825)). Spark gives `+0.0` where the reference now gives
`-0.0`, `CEIL` included, whose `BIGINT` casts back to `+0.0`. `Profile.spark` keeps the reference's
member there, and Spark's own function is a row within an open class (`Spark.roundOwn`,
`docs/trusted-base.md`).

Recomputes sinks: no. A stored result holds one member of the class, which the promise allows.

### D76. The reference raises where a zero's member decides the result

Decided 2026-11-29 by the maintainer (ruling 302;
[#2787](https://github.com/AlexanderNenninger/sverify/issues/2787)), in their words: "So we
should rule out a zero for now at these functions for 1.0 and should think of relaxing it to
indeterminate zeros later." Related: [D47](#d47-raise-value-or-open-where-engines-differ)'s rule 1,
as amended (ruling 299), and [D36](#d36-doubles-have-one-zero-and-one-nan).

Amended 2026-11-30 (ruling 335): IEEE division by a zero raises with issue kind `divByZero`,
under `on_division_by_zero`; `atan2` with `domain`. Ruling 302's "the issue kind is `domain` for
both" is withdrawn for division.

Under the reference, a function raises where its result differs between the two zeros of an
argument by more than a class. `atan2(y, x)` raises where `y` is a zero and `x` is a zero or
negative, `-∞` included: `atan2(±0.0, -1.0)` is `±π` and `atan2(±0.0, ±0.0)` is `±0` or `±π` in IEEE
754. The precondition is that `atan2`'s first argument is not a zero where its second is at most
0. With a positive `x` both zeros give a zero, one class, and with a zero `x` and another `y` the
result is `±π/2` by `y`'s sign. The issue is `domain`, so `on_domain_error` covers it.
`power` needs no change: a zero base under a negative finite exponent is `±∞` from finite
operands, already an error ([D38](#d38-no-operation-on-finite-doubles-overflows-to-infinity)), and under `-∞` both zeros give `+∞`.

IEEE division raises at a zero divisor, of either zero, as `/` does (`divByZero`; the user's
answer to ruling 306, U-2026-11-29-d76-division-nonzero): by `±0.0` it is `±∞` by the zero's sign.
Under every semantics, since a plan that asks for IEEE division asks for the reference's
option: `semantics="duckdb"` SQL `x / y` of doubles requires a nonzero divisor, as the default
semantics does ([D54](#d54-the-lift-refines-the-dialect), as amended). A `NULLIF(y, 0)` divisor
still verifies. What is lost is a contract of the `±∞` DuckDB gives at `x / 0.0`, and of
`cot(±0)`. With it no function reads a zero's sign under the reference.

Each engine's profile states the engine's own `atan2` and division there (`duckBin`,
`Polars.errBin`, `sparkBin`). Later, not started: relax the raise to
indeterminate zeros, where the reference allows the result for each member; that needs
`Rel.Allowed` to hold the value classes (ruling 298, after 1.0), and supersedes this decision.

Recomputes sinks: no. A plan that reached these inputs raises now, and a stored result computed
before is not read again.

### D77. What an engine runs, and what its soundness states

Decided 2026-12-05 by the theory advisor (rulings 312, 334, 338, 340, 342 and 343;
[#2539](https://github.com/AlexanderNenninger/sverify/issues/2539)). Amends
[D16](#d16-engine-correctness), whose definition of a correct run is unchanged.

An engine runs the plan sverify writes for it: the plan with the aggregate shims of the
engine's table and each sort key's NULL placement stated (`Rel.enginePlan`), its expressions
then lowered (`Engine.lower`). The trusted claim about that run is `Engine.RunsWritten`: what
the engine returns is a result its table allows for that plan, with the engine's own
functions. It names the engine's functions, where D16's `Engine.Runs` lets any functions the
table allows stand in, so `trusted-base.md` lists the rows and facts behind them per engine.
It holds where reached, except at the renderings `trusted-base.md` names
([#2824](https://github.com/AlexanderNenninger/sverify/issues/2824)).

An engine's soundness has two branches, decided per plan (`Engine.sound_join`):

- Branch (i), `Engine.SoundRuns`: where the plan clause holds (`Engine.loweredPlanB`) and the
  plan's lowered expressions reach only entries proved exact under Lean's own functions
  (`Rel.leanB`), every result the engine runs is one its approximate table allows for the
  plan. That table is the reference's, with the engine's choices at `sum_order`, `stat_algo`,
  `quantile_interp` and `window_sum_algo` (`ProfileTable.approx`), as
  `contract_sound_runs_near` already states. Where the plan reads no such option at which the
  engine moves, the result is one the reference allows.
- Branch (ii), `Engine.Sound`, unchanged: the model's rows are a result the reference allows,
  and the run rests on `Engine.Runs`.

Where a plan's lowered expressions reach a correcting entry, or its options lack a basis, the
engine's statement is the earlier one (`Rel.eval` under the side condition). `Rel.eval` leaves an engine's statement only on branch (i).

The checker decides a plan's branch per engine on request (`Engine.branchB`: only Lean-exact
entries reached, and the plan clause): the contract request's key `"d77_branch": true` adds
the report's `d77_branch`, with the reasons a plan stays on (ii). A default check decides
branch (ii) only ([#2987](https://github.com/AlexanderNenninger/sverify/issues/2987),
rulings 349 and 366). Spark's branch (i), `Engine.spark_soundRuns`, landed with #2824's S6
([#3026](https://github.com/AlexanderNenninger/sverify/pull/3026)).

Recomputes sinks: no. No verdict changes: branch (ii) is the earlier statement.

### D78. A NULL among an aggregate's values: `agg_nulls`

Decided 2026-11-30 by the theory advisor (rulings 329 and 330;
[#2824](https://github.com/AlexanderNenninger/sverify/issues/2824)).

The option `agg_nulls` states what an aggregate does with a NULL among its values: `SKIP` or
`KEEP`. The reference skips it, as `Measure.inputs` always has, so neither `Rel.eval` nor the
reference's relation changes. DuckDB's `list`, `first` and `last` keep a NULL
([duckdb-list-functions-nulls](../engines/duckdb/facts/duckdb-list-functions-nulls.json)), so
DuckDB's profile needs the option to state what DuckDB computes under `semantics="duckdb"`.

The option is read at `first` and `last`, which leave `agg.pick` for a group of their own,
`agg.first`, since DuckDB's `arg_min` skips NULL rows where its `first` keeps them
([duckdb-arg-min-nulls](../engines/duckdb/facts/duckdb-arg-min-nulls.json)). A list aggregate
reads it too once it has its group (ruling 316).

The option is read at the measure, before its NULLs are dropped. `Measure.AllowedP` has a third
case, `MeasureExtra`: where a table allows a behaviour the reference does not at `agg_nulls`, and
the values the measure keeps after its `FILTER` hold a NULL (`optionScope "agg_nulls"`, the one
scope function), the measure may give what its function gives over those values, NULLs included
(`Measure.KeptP`). `AggExtra`, which reads every other option on `Measure.inputs`, never sees a
NULL there.

Amended 2027-01-01 by the theory advisor (ruling 655, amendment B;
[#6583](https://github.com/AlexanderNenninger/sverify/issues/6583)). Until then the measure could
give any value. `DISTINCT` applies to the kept values too, as DuckDB's `list(DISTINCT v)` keeps one
NULL ([duckdb-agg-keeps-nulls](../engines/duckdb/facts/duckdb-agg-keeps-nulls.json)). The same
ruling narrows `tie_pick` (amendments B and C): a measure takes its rows in any order that keeps its
sort, so the row an engine reads first is one the core allows already. Where a table allows `first`
or `last` a behaviour the reference doesn't at `tie_pick` (`AggFn.TieOpen`), the result may also be
another member of that value's class: one of the values the measure keeps, or the class's canonical
value (`Measure.SameClass`), in a group and over a window's frame (amendment E). DuckDB gives the
canonical value of a list or a struct, its `any_value` over a window too
([duckdb-first-last-ties](../engines/duckdb/facts/duckdb-first-last-ties.json)); Polars and Spark
give a row's value ([polars-first-last](../engines/polars/facts/polars-first-last.json),
[spark-first-last](../engines/spark/facts/spark-first-last.json)). The reference keeps the row's
value. Polars's `array_agg` over a
group of only NULLs still may give any value, through `empty_group_aggregates`.

Where an engine keeps the NULL, the checker writes the measure with `AND NOT v IS NULL` added to
its `FILTER` (`AggShimKind.nulls`); under the reference that filter changes nothing.

Recomputes sinks: no. The reference's values do not change.


### D79. An integer literal counts at its own digits in decimal arithmetic

Decided 2026-11-30 by the theory advisor (ruling 336), with the maintainer's delegation ("follow
Fable", on ruling 296's open question about literals;
[#2643](https://github.com/AlexanderNenninger/sverify/issues/2643)).

In decimal `+`, `-`, `×` and `%`, an integer literal `v` is a `DECIMAL(max(1, digits(|v|)), 0)`,
and every other integer operand stays a `DECIMAL(19, 0)`, which holds every `BIGINT`
(`Parse.decType?`). For `d DECIMAL(15, 2)`, `1 - d` is `DECIMAL(16, 2)`, `100 * d`
`DECIMAL(19, 2)` and `d * (1 - d)` `DECIMAL(32, 4)`, where they were `DECIMAL(22, 2)`,
`DECIMAL(35, 2)` and `DECIMAL(38, 4)`. The Ibis producer and the SQL lift already typed a literal
so, Spark counts a plain literal's digits (fact `spark-decimal-int-literal-digits`), and DuckDB
counts its integer type's, `1 - d` being `DECIMAL(16, 2)` there too
(`duckdb-decimal-int-literal-digits`).

The rule is sound. A literal fits its own digits exactly, so the result types still hold every
exact result of operands within their types, and a narrower type adds no raise where the operands
fit. `Rel.eval`'s values do not change; only the declared precisions do. Fewer operands need
[D56](#d56-decimal--and---check-each-operand-at-the-results-scale)'s check, since a literal no
longer counts 19 digits.

Spark's writer casts every integer constant to `BIGINT`, which Spark counts at 20 digits, so its
refusal of a result past 38 digits at a scale above 6 reads 20 for a literal: Spark's type of the
SQL as written.

Recomputes sinks: no, as no value changes (no `MEANING_CHANGES` entry). A sink whose plan has an
integer literal in decimal arithmetic recomputes once, as its plan digest changes; the values are
the same. A Delta or Iceberg sink keeps its stored column type there: the
narrower values cast up into it (ruling 339, `sink_types`). A new sink takes the narrower type.

### D80. Environment values are inputs: the context source

Amended 2026-12-13 (ruling 448, [#4109](https://github.com/AlexanderNenninger/sverify/issues/4109);
the maintainer's answer, "Yes, 1900–2999", as the coordinator relayed it): the clock has a range.
`today` lies in 1900-01-01 … 2999-12-31 and `now` in the same days. Each run checks its binding
against it, and SQL that sverify writes for the user to run assumes it. "Every theorem holds for
every binding" below reads: for every binding in that range. The reference bounds a DATE and a
TIMESTAMP to 0001-01-01 … 9999-12-31 (D32), so a clock with the type's whole range left no room
for `CURRENT_DATE + 1 day`. #4109 builds it. Recomputes sinks: no.

Amended 2026-12-12 (ruling 434, [#354](https://github.com/AlexanderNenninger/sverify/issues/354)):
a parameter of the transformation is an input of the same kind: a column of the context source,
bound once per run by the caller. No engine computes it, so no engine fact gates it, and its
nullability is its type's. Recomputes sinks: no.

Decided 2026-12-10 by the theory advisor (rulings 385 and 386), on the maintainer's milestone
decision of 2026-12-10 ("Bring it into M4";
[#1098](https://github.com/AlexanderNenninger/sverify/issues/1098)).

Environment values are inputs. `CURRENT_TIMESTAMP` and `CURRENT_DATE` are columns of a one-row
source, bound once per run. The reference has no clock, and every theorem holds for every binding.

- The source is `sverify_context` (ruling 386 writes `sverify.context`; the input's name has no
  dot, which a written plan would read as a schema), with the columns `now` (`CURRENT_TIMESTAMP`, `NOW()`) and
  `today` (`CURRENT_DATE`, `TODAY()`), typed as the dialect types them: on DuckDB a
  `TIMESTAMP WITH TIME ZONE` and a `DATE`. `Rel.eval` and `Rel.Allowed` do not change: a source
  is a source. The two columns are independent, which is sound, since every pair of values
  includes the one a run reads.
- The source has one row, so a key or a row count of the plan survives the context's join: the
  checker reads it with the empty key `unique()`.
- A frontend reads these functions as the context only for a dialect whose engine fact gives one
  value per statement, which is what makes the lifted plan describe one run of the SQL as
  written: DuckDB's is the transaction's start (`duckdb-current-timestamp-per-statement`). For any
  other dialect they stay refused until its fact is probed.
- Where sverify runs a plan itself, it binds the context once per run as literals and the report
  shows the binding. A plan that reads the context is never maintained incrementally: it
  recomputes every run, and says the context is why
  ([#742](https://github.com/AlexanderNenninger/sverify/issues/742)).
- A contract cannot name the context (`requires` or `ensures` on `sverify_context`). The user,
  the session time zone, session parameters and fresh values (`random`, `uuid`) stay refused.

Recomputes sinks: no. No plan that sverify read before reads the context; a sink whose plan reads
it recomputes on every run.

Why: `now()` is in most pipelines (freshness windows, `loaded_at`), and the refusal sent each of
them back to the user. Read as an input, it costs the reference nothing: a proof over every
binding covers the run's binding. #1098's body calls this decision D32 and later reserved D33;
neither is its number.

### D81. The loose reading of a left join keeps no fact from its condition

Decided 2026-12-14 by the maintainer ("Accept now (Recommended)", as the coordinator relayed it),
on ruling 446 and the census they asked for first
([#3993](https://github.com/AlexanderNenninger/sverify/issues/3993), [#4019](https://github.com/AlexanderNenninger/sverify/issues/4019)).

The reference does not fix where a filter runs. The loose reading states every row on which a
condition may be evaluated, and the issue analysis reads it (`Rel.HasIssue`). For a left join it
is every pair of rows of the two sides, and every left row padded with NULLs, as an inner join's
is every pair. It keeps no fact from the join's condition.

- An expression above a left join is analysed on pairs that fail the condition. A plan whose
  proof that it cannot raise used a fact from the condition is reported "may raise": with
  `ON a.k = b.k AND b.d <> 0`, a `WHERE 10 / b.d > 1` above the join lists the division.
- The condition's facts still hold of the rows the join returns, so a postcondition proved from
  them stands. `Rel.eval` and `Rel.Allowed` do not change.
- It is one rule for every engine.

Recomputes sinks: no. No value changes; a report can list an issue it did not list before.

Why: by the probe reported on #3993, an engine turns a left join under a filter that rejects NULLs
into an inner join and evaluates the filter on rows the condition rejects, within its documented
contract. A left join under such a filter is an inner join, whose condition the loose reading
already treats as movable, and a rule kept for some engines only would put one engine's optimizer
into the reference's raise set. The census before the decision found no changed report in the
catalogue (139 queries, 16 with a left join), the goldens, the DuckDB replay (325 entries with a
left join) or eight dbt projects (1,878 models). One dbt project gave no evidence, and the Polars
and Spark replays were not run. #4019 builds it.

### D82. A computed timestamp keeps clear of the ends of 64 bits

Decided 2026-12-14 by the maintainer ("Reference raises (Recommended)", as the coordinator relayed
it), after their answer of 2026-12-13 on D32's sentence ("Keep the model if the engines are ok
with that.") and the probe it asked for (rulings 448 and 460,
[#4109](https://github.com/AlexanderNenninger/sverify/issues/4109)).

A timestamp that a plan computes has a magnitude of at most 2⁶³ − 2 microseconds.

- A sum or difference that gives a timestamp raises where it would be 2⁶³ − 1, −(2⁶³ − 1) or
  −2⁶³, as it raises past 64 bits.
- Subtracting a count from a timestamp is adding its negation: subtracting −2⁶³ raises, as
  negating that integer does.
- The difference of two timestamps is an integer and is unchanged.
- [D32](#d32-calendar-functions-work-on-the-references-timestamps-0001-to-9999)'s sentence on the
  type's range is corrected there: a computed timestamp may leave the years 0001 to 9999.

Recomputes sinks: no. The inputs concerned are some 292,000 years from 1970.

Why: the engines disagree there, and where engines disagree the reference raises
([D21](#d21-tighten-the-reference-where-it-stays-practical)). In the probe (DuckDB 2.0.1, Polars
2.2.0, Spark 4.3.0) every engine gave the model's sum and its day outside 0001 to 9999. DuckDB
raised at results of 2⁶³ − 1 and −(2⁶³ − 1), which are its infinities, so no shim reaches a value
there. DuckDB and Spark raised at a subtracted count of −2⁶³, and Polars gave the value. The probe
did not cover a timestamp with a time zone, an interval from a column, or Spark with ANSI off.

### D83. A substring's start of 0 is an option

Decided 2027-01-01 by the theory advisor (ruling 692,
[#6943](https://github.com/AlexanderNenninger/sverify/issues/6943)).

`substring` at a start of 0 is an option, `zero_start`, in the group `str.sub`, with the scope of a
call whose start is 0. The reference counts position 0 as the one before the first character
(`LEFT_OF_BEGINNING`, the name `negative_start` has for a start left of the first), so
`substring(s, 0, n)` gives the first `n - 1` characters. An engine may count it as the first
(`AS_FIRST`), and gives `n`: Spark does
([spark-substring](../engines/spark/facts/spark-substring.json)).

Recomputes sinks: no. The reference keeps the value it had, which is DuckDB's.

Why: without the option, no table could state what Spark computes there, and a plan under Spark's
own semantics was proved by a value Spark doesn't give. Such a plan is now unproved until the start
is shown not to be 0. On the portable route, the written query takes the substring from position 1
(`Shim.substr_from_one`).
