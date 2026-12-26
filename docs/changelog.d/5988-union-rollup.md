### A `UNION` with `ROLLUP` keeps its `BIGINT` column

A `UNION` of an `INTEGER` branch with one that groups a `BIGINT` expression by
`ROLLUP`, `CUBE` or `GROUPING SETS`, such as `SELECT 1 AS o UNION ALL SELECT
a::BIGINT * a::BIGINT FROM t GROUP BY ROLLUP (a::BIGINT * a::BIGINT)`, was proved
and then stopped when it ran, with `Integer value … not in range`
([#5988](https://github.com/AlexanderNenninger/sverify/issues/5988)). The report
gave the column the first branch's `INTEGER`. It's now `BIGINT`, as in DuckDB, and
arithmetic on the column is checked at 64 bits. Tables stored by such a query already
had a `BIGINT` column, so there is nothing to do for them.
