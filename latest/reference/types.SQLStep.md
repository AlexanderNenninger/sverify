## types.SQLStep


`sv.sql(query)`: SQL as a step of [Node.pipe](Node.pipe.md#sverify.Node.pipe), a transform with no


Usage

``` python
types.SQLStep(
    query,
    as_=None,
    dialect=SQL_DIALECT,
    semantics="portable",
)
```


contract whose inputs are the tables the query reads ([tables](types.Counterexample.md#sverify.types.Counterexample.tables)).

In `node.pipe(step, **inputs)`, the keyword inputs bind their own table names and the chained node binds to the one table left over; `name=` (stored as `as_`), if given, must be that table. Called directly, it takes every table by keyword: `step(orders=orders, customers=customers)`.


## Attributes


`query`  
The SQL query.

`tables`  
The tables the query reads, in the order it names them.

`as_`  
The `name=` of [sql](types.Needed.md#sverify.types.Needed.sql), the table the chained node must be, or None.

`dialect`  
The query's dialect (`"duckdb"`), as [sql](types.Needed.md#sverify.types.Needed.sql)'s.

`semantics`  
`"duckdb"` or `"portable"`, as [sql](types.Needed.md#sverify.types.Needed.sql)'s.
