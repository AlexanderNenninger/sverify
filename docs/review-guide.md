# Reviewing sverify's statements

The outside reviewer of
[#1090](https://github.com/AlexanderNenninger/sverify/issues/1090) reads the
reference semantics and the top-level theorem statements over a few hours.
The review judges whether each statement means what the READMEs say it
means. Proof style, Python, performance and coverage are out of scope.

For each statement, #1090 asks four questions:

1. Does it say what [python/README.md](../python/README.md) and
   [what sverify proves](what-sverify-proves.md) claim?
2. Are its hypotheses ones a user can establish?
3. Is anything proved about a definition that doesn't model what it's named
   for?
4. Which decision would you have made differently, and why?

Findings go into a new folder, `docs/reviews/`, as
`docs/reviews/<year>-<name>.md`, with the maintainer's answer to each.

## What to read, in order

1. [The core semantics' Terminology](core-semantics.md#terminology): the
   core, the reference profile, engine profiles and translations. Every
   statement below uses these words.
2. [The reference semantics](portable-semantics.md): what a plan means,
   from its [principles](portable-semantics.md#principles) to each
   option's value.
3. [What a result rests on](trusted-base.md), as far as
   [Kernel-checked](trusted-base.md#kernel-checked): how a `verify()` call
   reaches a theorem, step by step.
4. The statements below, with their [theorem cards](theorems/README.md).
   A card reads its statement line by line and runs an example.
5. The [trusted parts](trusted-base.md#trusted) and the
   [stated limits](trusted-base.md#stated-limits), then
   [where to look first](#where-to-look-first).

The decisions the statements rest on are in [decisions.md](decisions.md),
each under its D-number. [The proof map](proofs.md) names the theorem behind
every guarantee, including ones this page leaves out.

The definitions the statements share:

- [`Rel.Allowed`](../core/Sverify/Core/Allowed.lean): the set of results
  the reference allows for a plan.
- [`Rel.OrderAllowed`](../core/Sverify/Core/OrderAllowed.lean): the row
  orders it allows, with every value fixed.
- [`Rel.AllowedP`](../core/Sverify/Core/AllowedP.lean): the results a
  profile's table allows.
- [`Obs`](../core/Sverify/Core/Observations.lean) and
  [`ObsCtx`](../core/Sverify/Core/ObsEquiv.lean): what an observation of a
  result reads, such as rows as a multiset, and the values it equates.
- A postcondition is a column of the plan `Rel.emit (.project T es) mp`: the
  plan `T` with one Boolean expression per contract added, then emitted.

## Statements in scope

The table lists each statement in #1090's scope, with its module and the
axioms Lean prints for it. `sverify_dev.trusted_base` writes the axioms
column from `#print axioms` in
[`SubstraitLean/Examples.lean`](../SubstraitLean/Examples.lean). It reads a
build that checks the generated proofs. CI's `lean` job fails when the
column drifts.

Lean's three standard axioms are `propext`, `Classical.choice` and
`Quot.sound`. `Substrait.FloatCode.exp_fin` is the project's one axiom, a
fact about `exp` of a double ([trusted](trusted-base.md#trusted)).

<!-- axioms:start -->
| Theorem | Group | Module | Axioms |
|---|---|---|---|
| `contract_sound` | Contracts | `analysis/Sverify/Analysis/Contracts/Sound.lean` | propext, Classical.choice, Quot.sound |
| `contract_sound_all` | Contracts | `analysis/Sverify/Analysis/Contracts/Sound.lean` | propext, Classical.choice, Quot.sound |
| `contract_sound_allowed` | Contracts | `analysis/Sverify/Analysis/AllowedAnalysis.lean` | propext, Classical.choice, Quot.sound |
| `contract_sound_allowed_closed` | Contracts | `analysis/Sverify/Analysis/AllowedAnalysis.lean` | propext, Classical.choice, Quot.sound |
| `ContractCheck.check_proved_sound` | Contracts | `SubstraitLean/ContractCheck.lean` | propext, Classical.choice, Quot.sound |
| `ContractCheck.check_proved_on` | Engines | `SubstraitLean/ProvedOn.lean` | propext, Classical.choice, Quot.sound |
| `Engine.contract_sound` | Engines | `engines/Sverify/Engines/Sound.lean` | propext, Classical.choice, Quot.sound |
| `Engine.duckdb_sound` | Engines | `engines/duckdb/Sverify/DuckDB/Engine.lean` | propext, Classical.choice, Quot.sound |
| `Engine.polars_sound` | Engines | `engines/polars/Sverify/Polars/Engine.lean` | propext, Classical.choice, Quot.sound, Substrait.FloatCode.exp_fin |
| `Engine.spark_sound` | Engines | `engines/spark/Sverify/Spark/Engine.lean` | propext, Classical.choice, Quot.sound, Substrait.FloatCode.exp_fin |
| `Engine.contract_sound_runs` | Engines | `engines/Sverify/Engines/Sound.lean` | propext, Classical.choice, Quot.sound |
| `Rel.aeval_sound` | Analysis | `analysis/Sverify/Analysis/Contracts/Sound.lean` | propext, Classical.choice, Quot.sound |
| `Rel.mayIssues_sound` | Analysis | `analysis/Sverify/Analysis/Safety.lean` | propext, Classical.choice, Quot.sound, Substrait.FloatCode.exp_fin |
| `Rel.guardFree_sound` | Analysis | `analysis/Sverify/Analysis/Guards.lean` | propext, Classical.choice, Quot.sound, Substrait.FloatCode.exp_fin |
| `Lowering.duckdb_exact` | Lowering and lift | `engines/duckdb/Sverify/DuckDB/Lowering.lean` | propext, Classical.choice, Quot.sound |
| `liftDuckDB.total` | Lowering and lift | `engines/duckdb/Sverify/DuckDB/Lift/Duckdb/Table.lean` | propext, Classical.choice, Quot.sound |
| `liftReference_refines_duckdb` | Lowering and lift | `engines/duckdb/Sverify/DuckDB/LiftRefines.lean` | propext, Classical.choice, Quot.sound |
| `Rel.AllowedP_mono` | Refinement | `core/Sverify/Core/AllowedP.lean` | propext, Classical.choice, Quot.sound |
| `Rel.refines_of_perm` | Refinement | `analysis/Sverify/Analysis/AllowedAnalysis.lean` | propext, Classical.choice, Quot.sound |
| `Rel.optimize_refines` | Refinement | `analysis/Sverify/Analysis/Semantic.lean` | propext, Classical.choice, Quot.sound |
| `Refresh.no_corruption` | Refresh | `analysis/Sverify/Analysis/Refresh.lean` | propext, Quot.sound |
| `Refresh.record_describes_table` | Refresh | `analysis/Sverify/Analysis/Refresh.lean` | propext, Quot.sound |
| `Refresh.quiet` | Refresh | `analysis/Sverify/Analysis/Refresh.lean` | propext, Classical.choice, Quot.sound |
| `floatSumCR_mem` | Doubles | `core/Sverify/Core/FloatExact.lean` | propext, Classical.choice, Quot.sound |
| `floatAvgCR_mem` | Doubles | `core/Sverify/Core/FloatExact.lean` | propext, Classical.choice, Quot.sound |
<!-- axioms:end -->

To find a statement, search for its name after `theorem` in the module the
table gives. To check its axioms yourself, add `#print axioms
Substrait.<name>` to `SubstraitLean/Examples.lean` and run
`lake -R -Kcheck_generated=true build SubstraitLean.Examples`. Without
`-Kcheck_generated=true` the generated proofs are taken as proved, and the
axioms of a statement that depends on them can't be read.

Cards exist for `contract_sound`, `contract_sound_all`,
`contract_sound_allowed`, `contract_sound_allowed_closed`, the three engine
theorems, `AllowedP_mono`, `refines_of_perm`, `optimize_refines`, the three
refresh theorems and the two double bounds
([the list](theorems/README.md)). The other statements in the table have no
card.

`contract_sound`, `contract_sound_all`, `mayIssues_sound` and
`guardFree_sound` each have a second copy in
[`Knowledge.lean`](../analysis/Sverify/Analysis/Knowledge.lean). Each copy
restates its theorem with one hypothesis `hK : K.Sound cat` in place of
`hA`, `hF` and `hT`, and its proof is a call to the original. The checker
reaches the originals through those copies.

## What each statement assumes

Each hypothesis is established in one of four ways:

- the checker decides it, as a Boolean it computes on the plan;
- the run checks it on the data before the plan runs, such as the schemas
  and the preconditions;
- it is proved, by a theorem named here;
- it is trusted: nothing checks it.

A theorem card reads each hypothesis in full. The tables below sort the
hypotheses by who establishes them.

### Contracts

`contract_sound` says that a postcondition the analysis proves certainly
TRUE is TRUE on every row of `Rel.eval`. Certainly TRUE means the abstract
values of the column hold TRUE alone, neither FALSE nor NULL.
`contract_sound_all` says the same on every row order the reference allows
(`Rel.OrderAllowed`).

`contract_sound_allowed` extends it to every result the reference allows
(`Rel.Allowed`), double sums in any order included. Its postcondition is
narrowed to what the observation reads. Under `Rel.Allowed` every option
takes any value the reference leaves open. `Engine.contract_sound` applies
it to an engine's model through `Engine.Sound`, which places the model's
rows in `Rel.Allowed` ([Engines](#engines)).

`contract_sound_allowed_closed` replaces that theorem's `hsafe` with
`hclosed` and `hc`. `ContractCheck.check_proved_sound` ties the checker's
JSON answer to `contract_sound_all`.

| Hypothesis | Assumes | Established by |
|---|---|---|
| `hcat : cat.WF` | Each row of a table has the table's arity | Checked on the data (the schema check) |
| `hS`, `hpre` | Every row lies in its columns' declared sets, and meets the preconditions | Checked on the data, or proved from Delta and Iceberg metadata ([what sverify proves](what-sverify-proves.md)) |
| `hQ : Q.WF` (`contract_sound`, `contract_sound_all`) | The plan is well formed | The checker decides it (`Rel.checkWF`) |
| `hT : T.SoundAll` (`contract_sound`, `contract_sound_all`) | The window keys the analysis uses close the ties on every order | Proved from the key analysis (`Rel.keys_sound`) and the table keys, which the run checks |
| `hT : T.WF` (`contract_sound_allowed`) | The plan is well formed | The checker decides it |
| `hW` (`contract_sound_allowed`) | As `hT : T.SoundAll`, for the plan the observation reads | As `hT : T.SoundAll` |
| `hproved` | The abstract evaluation proves each postcondition column certainly TRUE | The checker decides it |
| `hsafe : T.FloatOpenSafe q ctx cat` | No open double measure feeds a value the observation reads | Discharged two ways only: by `hclosed` in the closed variant, or by `Rel.FloatOpenSafeP`, proved for a root aggregate and for plans without doubles ([#929](https://github.com/AlexanderNenninger/sverify/issues/929)) |
| `hclosed : T.closedB = true`, `hc : ctx.ReflAt q` | The plan has no open measures; the observation equates each value with itself | Replace `hsafe` in the closed variant. The checker decides `hclosed`; `hc` holds of every observation sverify builds ([the card](theorems/contract_sound_allowed_closed.md)) |
| `hsh`, `hrob`, `hq` | Each postcondition holds of every value within the shift its observation allows, and the observation reads rows as a multiset | The checker decides `hrob`. `hsh` and `hq` are assumed by `contract_sound_allowed` and its engine compositions. `check_proved_on` takes none of the three: for a closed plan it narrows `Rel.Allowed` to `Rel.OrderAllowed` and uses `contract_sound_all` |

### Analysis

`Rel.aeval_sound` says that every row of `Rel.eval` lies in the abstract
values the analysis computes for the plan. That includes rows on which an
operation raises: the reference keeps the value it computes there, and
reports the raise as an issue. `Rel.mayIssues_sound` says that every issue a
plan can raise is on the list `Rel.mayIssues` reports. `Rel.guardFree_sound`
says that when every reported issue is an assumed one, running the plan with
an engine's unchecked functions gives `Rel.eval`'s rows.

| Hypothesis | Assumes | Established by |
|---|---|---|
| `hcat`, `hA`, `hF`, `hT` | As `hcat`, `hS`, `hpre` and `hT : T.SoundAll` above | As above |
| `hwf : r.WF cat` | The plan is well formed | The checker decides it |
| `sz = true → r.Small cat` (`aeval_sound`), `hsmall : r.Small cat` | A window reads fewer than 2⁶² rows, an aggregate fewer than 2⁶³ | Trusted ([size hypothesis](trusted-base.md#trusted)). `aeval_sound` needs it only when its flag `sz` is set |
| `hs : r.looseSub = true` | Removing the guards' filters (`Rel.loose`) keeps every row below them. It is false on any plan with an `UNNEST`. At a left join the right side must keep the same rows as a set (`Rel.looseExact`), which is false on a filter, an inner join, a semi join or a `DISTINCT` there | The checker decides it ([`Guards.lean`](../analysis/Sverify/Analysis/Guards.lean)) |
| `hm` | `Rel.mayIssues` reports only assumed issues (`Issue.assumed`) | The checker decides it |
| `hI : I.Faithful` | The engine's functions agree with Lean's wherever Lean reports no issue | Trusted for the functions the SQL calls unguarded, from each engine's facts ([the trusted parts in detail](trusted-base.md#the-trusted-parts-in-detail)) |

### Engines

`Engine.Sound E side` is the definition the engine theorems instantiate.
Where engine `E` translates plan `r` to `r'` and `side` holds, the rows
`r'` computes with `E`'s functions are a result the reference allows for
`r`. `Engine.duckdb_sound`, `Engine.polars_sound` and `Engine.spark_sound`
prove it for each engine's side condition. `Engine.contract_sound` composes
it with `contract_sound_allowed`, and `ContractCheck.check_proved_on` with
the checker's answer. `Engine.contract_sound_runs` carries the contract to
the engine's actual result. A double `SUM` reaches the actual result only
through `Engine.contract_sound_runs_near`.

The engine theorems take the contract hypotheses above. The table lists
only the hypotheses they add.

| Hypothesis | Assumes | Established by |
|---|---|---|
| `hl : E.lower r = some r'` | The engine translates the plan | The checker computes the translation |
| `hsafe` (`Engine.contract_sound`, `Engine.contract_sound_runs`) | As in [Contracts](#contracts) | As in Contracts: `hclosed` or `Rel.FloatOpenSafeP` |
| `hD : DataMeets R data` (`check_proved_on`) | The data meets the request's schemas and preconditions | Checked on the data |
| `hclosed` (`check_proved_on`) | The plan has no open measures | The checker decides it |
| DuckDB's side, `NoRaiseSide` | The lowered plan doesn't raise | Proved by `check_noRaise_duckdb` from a guard-free report with no issues. It also needs `hsmall`, `looseSub`, the declared rows per key (`hP : RowsPer`, checked on the data), a request verified under the reference (`href : R.underReference = true`) and the data meeting the request (`hD : DataMeets`, checked on the data) |
| Polars's side, `PolarsSide` | `GuardFreeSide` with an exact lowering (`Rel.ExactOnB`, or `Rel.ExactOnDiv` for its divisions), or `NoRaiseSide` | The checker decides the plan part (`Engine.GuardFreePlan`); the data part (`Engine.GuardFreeData`) is the preconditions and `hsmall` |
| Spark's side, `SparkSide` | Every double in the data is a double's code (`Catalog.Dbl`), the constants are doubles (`Rel.ConstsDbl`), and `GuardFreeSide` with an exact lowering, or `NoRaiseSide` | The checker decides the constants and the plan part; `Catalog.Dbl` is a fact of every Arrow `float64` column (ruling 248); the rest as for Polars |
| `hrun : E.Runs cat T out` | The engine's actual result is one its own profile's table allows ([D16](decisions.md#d16-engine-correctness)'s trusted claim) | Trusted ([engines](trusted-base.md#trusted), [the trusted parts in detail](trusted-base.md#the-trusted-parts-in-detail)) |
| `htr : transferB …` | The engine's choices are the reference's at every option the plan reads | The checker decides it. It fails at `sum_order` on every engine, so a double `SUM` needs `Engine.contract_sound_runs_near` instead |

The engine's model in these theorems is the engine's scalar functions over
the reference's relational evaluator. That the engine's joins, windows and
row numbering are the reference's is part of `Engine.Runs`. The writers
that print the SQL or the Polars calls are tested
([what a proved engine run covers](trusted-base.md#what-a-proved-engine-run-covers)).
Snowflake is out of tree, and its profile is private, so it is out of
scope here.

### Lowering and lift

`Lowering.duckdb_exact` says that every expression the generated DuckDB
lowering produces is exact on `Profile.duckdb {}`, DuckDB's profile at its
default settings (`Expr.Exact`). Where the lowered expression doesn't raise,
its value there is the reference's value.
`liftDuckDB.total` says that the lift of DuckDB's SQL has an entry for
every function it doesn't refuse. It has no hypothesis.
`liftReference_refines_duckdb` says that each entry of the reference's lift,
where it gives a value, gives DuckDB's value of the function it lifts (D54).
Its hypotheses are `hE`, that the entry is in the reference's lift, `hx`,
that the arguments have the function's argument types, and `h`, that the
entry gives a value.

These statements read values only. The trusted part is the profile:
`Profile.duckdb` is what DuckDB computes, as its
[facts](../engines/duckdb/facts/) record it.

### Refinement

`Rel.RefinesUpTo o ctx cat q r` is a definition: every result `q` allows is,
up to the observation `o`, one `r` allows. A correct rewrite may narrow the
set of allowed results. `Rel.RefinesBag` is the case where the observation
reads rows as a multiset.

`Rel.refines_of_perm` concludes `RefinesBag` for a rewrite with no open
choices whose rows are the original's in some order.
`Rel.optimize_refines` concludes it for the rewrites the checker makes from
a contract's keys and facts. `Rel.AllowedP_mono` says that a profile whose
choices are within another's allows no more results. It has no hypothesis
beyond the containment of the two profiles' tables.

| Hypothesis | Assumes | Established by |
|---|---|---|
| `hcat`, `hA`, `hF` | As `hcat`, `hS` and `hpre` above | As above |
| `hK : K.Hold cat` | The table keys hold on the data | Checked on the data |
| `hR : R.Hold cat` (`optimize_refines`) | The foreign keys hold on the data | Checked on the data |
| `hwf` | The plan is well formed | The checker decides it |
| `hd : detPlan … = true` | The rewritten plan leaves no choices open | The checker decides it |
| `h` (`refines_of_perm`) | The two plans' rows are a permutation of each other | Proved for each rewrite |

### Refresh

`Refresh.no_corruption`, `Refresh.record_describes_table` and
`Refresh.quiet` are about the refresh protocol, a transition system with
crashes, late writes, lost acknowledgements and racing writers
([its findings](refresh-findings.md)). Each assumes that the state is
reachable (`Reachable`). `Refresh.record_describes_table` also assumes that
the record is kept (`hk : kept s.log = true`). `Refresh.quiet` also assumes
that no write of a crashed process is in flight (`hz : s.zombies = []`).

The model takes the source to be durable: its version names its contents and
only grows, and its table is never dropped and created again. A source that
can't restore, whose versions count one process's reads (#965), or that is
recreated with lower versions (#516, #1025) is outside the model
([`Refresh.lean`](../analysis/Sverify/Analysis/Refresh.lean)'s header).

`Refresh.quiet` proves that the processes' own steps bring the sink to the
deployed plan's state of the source. That the processes take those steps,
the fairness half of convergence, is assumed.

### Doubles

D25, D30 and D31 fix the reference's values for doubles:

- a `SUM` or `AVG` is the exact sum rounded once
  ([D25](decisions.md#d25-float-aggregates-are-correctly-rounded-exact-sums));
- `VAR_*`, `STDDEV_*`, `COVAR_*` and `CORR` are the exact moments rounded
  once
  ([D30](decisions.md#d30-statistical-aggregates-are-correctly-rounded-exact-moments));
- `+ − × ÷` is the exact result rounded once
  ([D31](decisions.md#d31-double-arithmetic-is-exact-rounded-once)).

`floatSumCR_mem` and `floatAvgCR_mem` bound D25's values from bounds on the
inputs. Their hypotheses are that the list of values is non-empty (`hne`),
holds at most 2³² values, and has bounds within 2¹⁴⁷⁴. How far an engine's
result may be from these values is proved over the reals in
[`float-bounds/`](../float-bounds/), a separate Lean package with Mathlib
([float error bounds](float-bounds.md)). The step from those bounds to the
report's tolerance is trusted
([stated limits](trusted-base.md#stated-limits)).

## Trusted base

[What a result rests on](trusted-base.md#trusted) lists every trusted part,
one row each. A test fails when a new one appears without a row. The parts:

- Engine facts: each engine profile states what the engine computes, from
  its facts in `engines/<engine>/facts/`. Each fact names the probe or
  source it comes from. An engine profile is an engine fact.
- `Engine.Runs`: that the engine returns a result its table allows for the
  plan it is given ([D16](decisions.md#d16-engine-correctness)'s claim;
  [D77](decisions.md#d77-what-an-engine-runs-and-what-its-soundness-states)
  says which plan that is).
- The parser: that `parse` gives the input JSON the meaning Substrait gives
  it. The round trip `parse (write r) = r` is tested.
- The writers: the SQL and the Polars calls that compute the lowered plan
  are tested on every route.
- The Python glue: the one place that decides a verdict, the routes and the
  frontends (the Ibis producer and the SQLGlot lift).
- The size hypothesis `Rel.Small`, and the axiom `FloatCode.exp_fin`.

## README sentences to check

- [README.md](../README.md), the paragraph that opens "Sverify proves a data
  pipeline's contracts before it runs": the claim that sverify proves
  agreement against each engine's model where the report allows it
  (`check_proved_on`), and the three parts it says rest on tests.
- [python/README.md](../python/README.md): the opening claims and the
  description of a proved verdict.
- [What sverify proves](what-sverify-proves.md): each guarantee and the
  theorem it names.

## Where to look first

These places carry the most weight per line, or were the subject of
findings on 2026-12-11.

1. `Engine.Runs` and the engine profiles. Each engine theorem is about the
   engine's model, and the step from model to engine is trusted. Check that
   no README sentence claims more than the model.
2. `Rel.looseSub` in `guardFree_sound`, `Engine.GuardFreePlan` and
   `check_noRaise_duckdb`. It is load-bearing. Since
   [ruling 391](ledger.md#f391), a left join whose right side is a filtered
   scalar aggregate has a non-null right side in the analysis. The real run
   can pad it with NULL. Dropping the hypothesis would make the theorem
   false ([#83](https://github.com/AlexanderNenninger/sverify/issues/83),
   the counterexample of 2026-12-11).
3. Bounds on rows that raise. `aeval_sound` covers rows on which a cast or
   an operation raises, with the value the reference keeps there. A bound
   that holds only where the run doesn't raise would make it false. One such
   bound is a `DECIMAL(p, s)` cast's result fitting in p digits
   ([#3264](https://github.com/AlexanderNenninger/sverify/issues/3264),
   ruling 393). Check that no statement about values assumes a clean run
   without saying so.
4. `Rel.Small`. It is trusted, and it appears in every runtime-error and
   engine theorem. Two bounds lean on its 2⁶³ rows for an aggregate:
   Spark's `DECIMAL(38,0)` sum shim (`Spark.partial_sums_fit_small`), and
   the check of the assumed issues, which sums in 38 digits
   (`Measure.wide`). For a decimal `SUM` that check holds fewer rows than
   `Rel.Small` allows, at least 10¹¹, and past them the engine raises
   ([stated limits](trusted-base.md#stated-limits)).
5. Doubles in open positions. `transferB` fails at `sum_order` on every
   engine, so `Engine.contract_sound_runs` covers a double `SUM` only through
   `Engine.contract_sound_runs_near`. That theorem's `Rel.FloatOpenSafeP` is
   discharged for a root aggregate and for plans without doubles, and for
   no other shape
   ([#929](https://github.com/AlexanderNenninger/sverify/issues/929)).
6. The writers. A writer bug gives wrong rows under a proved verdict. In
   0.10.0 the Polars translation read a left join's input twice and could
   number its rows differently each time
   ([#3072](https://github.com/AlexanderNenninger/sverify/issues/3072)).
7. Names against definitions (question 3). For instance, `Rel.Allowed` is
   the reference's set of results, and `Rel.AllowedP` a profile's. A theorem
   whose conclusion is `Rel.Allowed` says nothing about an engine's own
   table without `Engine.RefWithin`.

## Next

Write your findings into `docs/reviews/<year>-<name>.md`, one section per
finding. The maintainer answers each one, files the issues it raises and
corrects the READMEs where a claim is wrong. A finding that changes the
reference gets its D-number in [decisions.md](decisions.md).
