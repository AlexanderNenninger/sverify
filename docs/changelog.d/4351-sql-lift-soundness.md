### SQL lift: seven more queries mean what DuckDB computes

The SQL lift no longer gives values DuckDB does not compute for these queries ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)):

- A CTE named `sverify_context` is refused: it replaced the `CURRENT_DATE` and `CURRENT_TIMESTAMP` sverify supplies.
- A `USING`, `NATURAL`, `RIGHT` or `FULL` join after a comma join is refused. DuckDB joins it to the sources after the comma alone.
- An `UNNEST` inside a scalar subquery belongs to the subquery. It no longer multiplies or replaces the outer query's rows.
- `list_extract(l, (1))` reads the first element, and an index that is not a number written out is refused.
- `GROUP BY ALL` no longer groups by a constant select item, so an aggregate over no rows keeps its one row. An item whose only columns are a subquery's is refused.
- A unit of `date_trunc`, `date_diff`, `date_sub` or `date_part` read from a column is refused. It was read as the unit its name spells.
- `USING SAMPLE` and `TABLESAMPLE` are refused before a rewrite can drop them. A correlated subquery counted the rows its sample left out.
