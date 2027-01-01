# Verifying: the two paths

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

Sverify proves a plan in one of two ways. Under the portable semantics, the default, it proves the plan once and carries the proof to each engine through a translation ([what a proved run covers](trusted-base.md#what-a-proved-engine-run-covers)). Under an engine's own profile, it proves what that one engine computes. The [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics) argument of [verify](../reference/verify.md#sverify.verify) picks the path, and the report says which one a run took.


# Under the portable semantics

By default, sverify proves the plan under the portable profile ([The core and the profiles](core-and-profiles.md)). That is what `sv.verify(plan)` and `@sv.transform(...)` do, and what `semantics="portable"` asks for:

- The proof is strict. Where engines disagree on an edge case (overflow, division by zero, a NaN or `±∞` an operation creates), the portable semantics raises, and the plan is proved only where its preconditions rule that case out ([the raise set](rejections.md)).
- One proof carries to every engine. A run on DuckDB, Polars or Spark takes the route `translated`. Sverify writes the plan for the engine with every choice spelled out. It adds a shim wherever the engine's value differs from the portable profile's (a truncating division, a NULL placement). Lean theorems prove each engine's expression lowering, shims included, against a model of the engine's functions. The writer that prints the lowered plan, with its joins, windows and row numbering, is tested ([the proofs](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md); [what a proved run covers](trusted-base.md#what-a-proved-engine-run-covers)).
- The portable semantics leaves some choices open, such as the order of tied rows. It fixes a sum of doubles as the exact, correctly rounded sum, which no order of the values changes; an engine adds in an order of its own. Each engine's pick is one the proof covers, or within the plan's bound on doubles.

Use this path for a plan that must run on more than one engine, or that may move between engines later.


# Under an engine

`semantics="duckdb"` proves the plan under that engine's profile, and `semantics="substrait"` under Substrait's:

- The proof is about what that engine computes. A plan whose meaning depends on the engine can be proved here and not under the portable semantics. Under `semantics="polars"`, integer `%` floors, so `-7 % 2` is `1` and `_.odd >= 0` holds. The portable semantics does not prove it.
- Under `semantics="duckdb"`, a run on DuckDB takes the route `native`: the engine runs its own operations, with no shim.
- A run on an engine other than the one the proof is for takes the route `transfer`, where the other engine's choices are within this profile's at every option the plan reads. The checker decides this, and a Lean theorem proves it sufficient. Where it doesn't apply, sverify refuses the run. A theorem covers a run on Polars end to end when the plan is on its exact route and runs as written, over inputs that [can't change between the check of the preconditions and the run](trusted-base.md#the-trusted-parts-in-detail). The route names the theorem ([\#3811](https://github.com/AlexanderNenninger/sverify/issues/3811)). A request with `semantics="polars"` runs through the portable route, with Polars's verdict beside it as [meaning](../reference/cli.ExitCode.md#sverify.cli.ExitCode.meaning).
- `semantics="substrait"` proves a plan under Substrait's extension YAMLs, open wherever they say nothing. Sverify proves it under the portable semantics and checks that Substrait allows nothing more at the options the plan reads. Where Substrait allows more, the report names those options and the plan is unproved.

Under `semantics="spark"` or `semantics="polars"`, the report gives the verdict under the engine's own profile as `Report.meaning`. The rest of the report is the portable route's, and the route to those engines is `translated` ([the engine's own report](engine-profiles.md#the-engines-own-report)).

`sv.sql` and `sv.verify` read SQL in the dialect their `dialect=` argument names, DuckDB's by default; sverify-spark adds Spark SQL. The type names in `sv.verify`'s [tables](../reference/types.Counterexample.md#sverify.types.Counterexample.tables) are the dialect's too. A SQL condition in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) or `ensures` is DuckDB's SQL whatever the query's dialect, so a contract means the same beside any query. It may name its table `t`, as in `t.id > 0`, unless the table has a struct or map column `t`: sverify can't read a field in a condition yet, and refuses the name. Sverify verifies the query under the portable semantics like everything else. With `semantics="duckdb"`, sverify reads a `sv.sql` node as DuckDB computes it.


# Choosing a path

| You want | `semantics=` | Route on the engine |
|----|----|----|
| One proof for every engine | `"portable"` (the default) | `translated` |
| What DuckDB computes, on DuckDB | `"duckdb"` | `native` |
| The same plan on a second engine | `"portable"` | `translated` |
| The same plan on a second engine | `"duckdb"` | `transfer`, else refused |
| What any Substrait consumer may compute | `"substrait"` | no engine route: the plan is certified against the spec, exported like any plan |

`report.run(con, engine)` and `node.refresh(engine=...)` choose the route themselves (`route="auto"`, the default). They run the plan only if a route applies. To ask for one route, pass `route="translated"`, `"native"` or `"transfer"`; sverify then says why that route fails, if it does.


# What the report says

- `report.semantics` names the profile the proof is under.
- `report.routes[engine]` records the route a run took, with its class:
  - `exact`: every result the engine's model gives at the options the plan reads is one the proof covers;
  - `observed`: equal to one up to the report's lenses, such as doubles within the plan's bound;
  - `shim`: either, after a proved fix;
  - [refused](../reference/types.Route.md#sverify.types.Route.refused).
- `route.evidence` says whether the plan's result on that engine follows from the engine's profile ([proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved)) or not (`tested`). `route.why` gives the reason, `route.theorems` names the proofs, and `route.engine_facts` the engine facts behind them ([what a proved run covers](trusted-base.md#what-a-proved-engine-run-covers)).
- A refusal raises [sverify.errors.RouteError](../reference/errors.RouteError.md#sverify.errors.RouteError) and names its reason: the options where the engine's choices differ, with the facts that record them. A plan verified under one engine and run on another says which [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics) would carry over: `verify with semantics='portable' to run on duckdb`.

[Routes, classes and profiles](../examples/how-to-engines-and-sql.md#routes-classes-and-profiles) has the details and what to do about a refusal. [The portable semantics](../semantics/portable-semantics.md) states what each option does under the portable semantics.
