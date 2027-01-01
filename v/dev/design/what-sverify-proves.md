# What sverify proves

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

In sverify you write a data transformation as usual, in [Ibis](https://ibis-project.org) or SQL. You state what it assumes about its inputs ([requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires)) and what it guarantees about its output (`ensures`). A checker written in [Lean](https://lean-lang.org) proves the guarantees for every possible input, or says why it can't ([what is proved](proved-theorems.md)).

- Contracts are proved before the job runs. `not_null`, [unique](../reference/unique.md#sverify.unique), ranges and relations between columns hold on every input that meets the preconditions. Division by zero, overflow and bad casts are ruled out, except the issues the plan assumes (an integer `SUM` that may leave 64 bits, an operation on finite doubles that may overflow). The [runtime-error theorems](proved-theorems.md#runtime-errors) list what is ruled out. Where the plan assumes such an issue, the verdict is `proved_with_checks`, and each run checks `Report.assumed` on the data ([verdicts](report.md)). Sverify checks the preconditions you state, and those it infers, on each batch before the run, or proves them from Delta and Iceberg metadata. It refuses a batch that breaks one before anything runs.

- A route takes the proof to the engine. With `route="auto"`, sverify runs the plan on DuckDB, Polars or Spark by one of three routes:

  - `native`: the plan was proved under the engine's own profile.
  - `translated`: through the portable profile's translation.
  - `transfer`: a check that the engine's choices are within the proof's.

  A theorem covers a run on Polars end to end when the plan is on its exact route and runs as written, over inputs that [can't change between the check of the preconditions and the run](trusted-base.md#the-trusted-parts-in-detail). The route names the theorem ([\#3811](https://github.com/AlexanderNenninger/sverify/issues/3811)). A request with `semantics="polars"` runs through the portable route, with Polars's verdict beside it as [meaning](../reference/cli.ExitCode.md#sverify.cli.ExitCode.meaning).

  The route names the plan's class on that engine: exact, equal under lenses the postcondition states (a float tolerance is one such lens), or exact or observed after a shim. Where no route applies, sverify refuses the plan with the reason ([routes and classes](../examples/how-to-engines-and-sql.md#routes-classes-and-profiles)).

  The proofs are about a model of each engine's scalar functions, and each engine's lowering, shims included, is proved against that model. The writers' SQL and the Polars translation are tested against the lowered plan ([what is trusted](trusted-base.md)). DuckDB, Polars and Spark are characterized fact by fact, with the evidence for each ([the ledgers](../ledgers/)).

- Postconditions say what the result's consumer observes. By default, that is doubles within the plan's bound (`floats="plan"`), which the report prints. [Float error bounds](float-bounds.md) proves the bounds over the reals. [What is trusted](trusted-base.md) lists the step from them to the report's bound, and how far the models are tested. `sv.equivalent(floats=sv.within(abs=1e-6))` states a tolerance, which [verify](../reference/verify.md#sverify.verify) checks against that bound. `sv.equivalent` also states rows as a sequence or a multiset, and one zero. A sink states what a rerun must reproduce (`reproducible=`), and sverify refuses a refresh whose engine can't promise it.

- Sverify keeps results up to date from the changes. It reads them from Delta's Change Data Feed or Iceberg's appends, through delta plans proved equal to a full recompute ([the theorem](proved-theorems.md#incremental-view-maintenance)). It writes the results to sinks exactly once, with the contract attached.


# Portable semantics and engines

By default sverify checks a plan against the portable semantics, written in Lean. [The portable semantics](../semantics/portable-semantics.md#principles) gives its four principles and its choices.

The portable semantics raises where engines disagree on an answer ([the raise set](rejections.md)), so a proved plan runs alike on each engine. Among those cases are an operation on finite doubles that overflows to `±∞`, `power(-inf, 0.5)`, a `MEDIAN` between `-inf` and `+inf`, and a constant subexpression that raises. The SQL and Ibis frontends read `p AND q` so that `q` runs only where `p` is not FALSE (`OR`: not TRUE), and `semantics="duckdb"` evaluates both operands ([errors under `AND` and `OR`](../semantics/portable-semantics.md#null)). A plan proved under the portable semantics creates no NaN and no `±∞` its inputs did not hold. The verdict [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) is about the portable semantics. A run may still stop at a limit of its engine, on a check that the route to that engine lists ([float bounds](float-bounds.md)).

`semantics="duckdb"`, `"polars"` and `"spark"` check a plan under what that engine does. `semantics="substrait"` checks it under Substrait's extension YAMLs, open wherever they say nothing ([the Substrait profile](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md#the-substrait-profile)).

Sverify runs plans on DuckDB, Polars and Spark, and writes DuckDB, Spark and Snowflake SQL. [Engines](../semantics/stability.md#engines) says which are in the 1.x promise, with their profiles and translations.

Polars refuses a few things DuckDB runs, among them `md5`, `sha256` and the black boxes. Its plugin's [refuses](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.refuses) ([`sverify_polars`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/src/sverify_polars/__init__.py)) gives each refusal's reason. A function another engine's plugin lists under `functions` runs only on the engines that list it ([`_support.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/_support.py)). Each refusal's message names its reason or links the [open coverage issues](https://github.com/AlexanderNenninger/sverify/issues?q=is%3Aopen+label%3Acoverage).
