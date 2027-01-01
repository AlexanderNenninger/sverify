## Report.to_sql()


The verified plan as SQL whose meaning is the proof's, in


Usage

``` python
Report.to_sql(
    dialect=None,
    *,
    optimize=False,
)
```


[dialect](types.Reading.md#sverify.types.Reading.dialect).

The SQL computes the proved plan; the checks [run](Report.run.md#sverify.Report.run) makes on the data first are left to you (see Returns). Under the default observation (`rows="multiset"`) a window over ties is written with its own sort keys alone for every dialect: which tied row gets which number is open in the portable semantics, so any engine's choice is allowed, and [deterministic](types.Route.md#sverify.types.Route.deterministic) is False. Under `rows="sequence"` the numbering must follow the input's order, which no dialect can write for ties: the window is refused ([RouteError](errors.RouteError.md#sverify.errors.RouteError) on DuckDB and Spark, [UnsupportedError](errors.UnsupportedError.md#sverify.errors.UnsupportedError) on Snowflake, whose tables have no row order). On Snowflake a [deterministic](types.Route.md#sverify.types.Route.deterministic) report lifts it. A plan verified under an engine's semantics (`semantics="duckdb"`) is written only for an engine its route reaches (`sverify.routes.choose`). Snowflake takes plans verified under the portable semantics. Run the SQL on data that meets the preconditions ([requires](ContractedTransform.md#sverify.ContractedTransform.requires)); [run](Report.run.md#sverify.Report.run) checks them first ([check_inputs](Report.check_inputs.md#sverify.Report.check_inputs)).


## Parameters


`dialect: Any = None`  
`"duckdb"`, `"snowflake"` or `"spark"`, or a [Dialect](sql.Dialect.md#sverify.sql.Dialect) ([sverify.sql.dialect_of](sql.dialect_of.md#sverify.sql.dialect_of)). Default: the default engine's (DuckDB's where it is installed).

`optimize: bool = ``False`  
Write the plan the checker rewrote with the facts of the preconditions (`docs/optimizations.md`, "When an engine runs a rewrite"), where it gave one. A rewrite is taken by default exactly where its preconditions are checked on the data, and nothing checks the data this SQL runs on: it gives the plan's rows only on data that meets the preconditions it reads, so pass it only for data you know meets them. The SQL then starts with a comment naming each of them in the terms of [requires](ContractedTransform.md#sverify.ContractedTransform.requires), and has none where the rewrite reads none. Default False: the plan as written.


## Returns


`str`  
One SQL query, reading the plan's tables by the names it was

verified with. It keeps the checks written into the query, such

as integers at their declared width. It leaves to you the

preconditions, for which it writes no comment, and two kinds of

check, each with a comment at its start. One is the margin check:

a `HAVING` on a `SUM` or `AVG` of doubles keeps the proved rows only

where no group lies within its bound of the threshold

(`docs/float-bounds.md`). The other is the check of each assumption

in [assumed](types.Issue.md#sverify.types.Issue.assumed): the query raises where the engine computes a value that

breaks one, and an engine may skip a value that the result doesn't need.


## Raises


`ValueError`  
The report has no plan (it was not made by [verify](verify.md#sverify.verify)), [dialect](types.Reading.md#sverify.types.Reading.dialect) is unknown, or the plan reads the context where the dialect cannot bind it (no engine fact, a statement count above one, or another type).

`sverify.errors.UnverifiedRunError`  
The plan is not proved.

`sverify.errors.RouteError`  
No route takes the plan to the dialect's engine.

`sverify.errors.UnsupportedError`  
The dialect cannot express the plan.


## Examples

``` python
report = sv.verify(
    "SELECT host, max(cpu) AS m FROM t GROUP BY host",
    tables={"t": t},
    ensures=[sv.unique("host")],
)
print(report.to_sql("snowflake"))
```
