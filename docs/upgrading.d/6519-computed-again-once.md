After this upgrade, the first refresh computes some Delta and Iceberg tables again, once, since
sverify now writes another plan for the same query. The rows stay the same, and an integer column
keeps its stored type. Later refreshes are incremental again. These tables are affected:

| The node's query | Engines | Issue |
|---|---|---|
| Groups by a cast to `BIGINT` of a narrower integer: `SELECT CAST(a AS BIGINT) AS o, count(*) FROM t GROUP BY 1` over a `SMALLINT` `a` | DuckDB, Polars, Spark | [#6519](https://github.com/AlexanderNenninger/sverify/issues/6519) |
| Casts a computed integer to `INTEGER` or a narrower type: `CAST(COALESCE(a, b) AS SMALLINT)`, `CAST(max(a) AS SMALLINT)`, or a cast around a `CASE`, `GREATEST`, a window function or a subquery's column | DuckDB, Polars, Spark | [#6447](https://github.com/AlexanderNenninger/sverify/issues/6447) |
| An `sv.sql` step over a table with a `STRUCT` column, or a map with struct values, that the query never names | Polars | [#6516](https://github.com/AlexanderNenninger/sverify/issues/6516) |
| Any step, also one in Ibis, over a table with a list of structs that the query never names | Polars | [#6516](https://github.com/AlexanderNenninger/sverify/issues/6516) |

That refresh reads the node's sources in full and writes its table in full, so plan for its run
time. In `report.output`, the type of the first query's key changes from the narrow type to
`BIGINT`.

Where the sources no longer give all the rows a table holds, such as a source that purges its old
rows, the refresh raises `SinkKept` and deletes nothing. It does so at every later refresh too.
Write such a node to a new sink, and keep the old one as the record of the earlier rows.
