### A node's SQL is its report's SQL

`Node.to_sql` wrote its plan apart from the report. A step that read
`CURRENT_DATE` gave SQL reading a `sverify_context` table it never bound,
and under `semantics="duckdb"` a double that overflows raised an error
where DuckDB gives infinity. The node now writes its plan as its report
does: the route's doubles, the tie-free windows and the context bound to
the engine's own clock
([#4501](https://github.com/AlexanderNenninger/sverify/issues/4501)).
