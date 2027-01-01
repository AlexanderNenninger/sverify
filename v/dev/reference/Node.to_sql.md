## Node.to_sql()


The node's stage as SQL, in [dialect](types.Reading.md#sverify.types.Reading.dialect): what [refresh](Node.refresh.md#sverify.Node.refresh) runs for a


Usage

``` python
Node.to_sql(dialect=None)
```


full recompute, with the checks inside the query, and the meaning the proof gives it. Windows of a [deterministic](types.Route.md#sverify.types.Route.deterministic) report need no row-order tiebreak ([Report.to_sql](Report.to_sql.md#sverify.Report.to_sql)).

The SQL reads the sources and stored nodes upstream by their names ([internal_plan](Node.internal_plan.md#sverify.Node.internal_plan)). A node whose contract is not proved is refused, as [refresh](Node.refresh.md#sverify.Node.refresh) refuses it; a node without a contract (a source, or a plain function's result) has no proof to check. The SQL starts with a comment for each threshold on a sum of doubles and each assumption (`Report.assumed`) that a refresh checks on the data, whichever step of the stage has it, as in [Report.to_sql](Report.to_sql.md#sverify.Report.to_sql).


## Parameters


`dialect: Any = None`  
`"duckdb"`, `"snowflake"` or `"spark"`, or a [Dialect](sql.Dialect.md#sverify.sql.Dialect) ([sverify.sql.dialect_of](sql.dialect_of.md#sverify.sql.dialect_of)). Default: the default engine's (DuckDB's where it is installed).


## Returns


`str`  
One SQL query.


## Raises


`ValueError`  
[dialect](types.Reading.md#sverify.types.Reading.dialect) is unknown.

`sverify.errors.UnverifiedRunError`  
The node's contract is not proved.

`sverify.errors.RouteError`  
No route takes the plan to the dialect's engine.

`sverify.errors.UnsupportedError`  
The dialect cannot express the plan.


## Examples

``` python
node = orders.pipe(paid)
print(node.to_sql("snowflake"))
```
