After this upgrade, the first refresh computes some Delta and Iceberg tables again, once, since
sverify now writes another plan for the same query. The rows stay the same, and an integer column
keeps its stored type. Later refreshes are incremental again. These tables are affected:

| The node's query | Engines | Issue |
|---|---|---|
| Groups by a cast to `BIGINT` of a narrower integer or a `BOOLEAN`: `SELECT CAST(a AS BIGINT) AS o, count(*) FROM t GROUP BY 1` over a `SMALLINT` `a`; also a cast around `a + a` or a `CASE` of integer constants | DuckDB, Polars, Spark | [#6519](https://github.com/AlexanderNenninger/sverify/issues/6519) |
| Groups by a constant `NULL`, or by a `CASE` of nothing but `NULL`s: `SELECT NULL::DATE AS o, count(*) FROM t GROUP BY 1` | DuckDB, Polars, Spark | [#6709](https://github.com/AlexanderNenninger/sverify/issues/6709) |
| Selects an element of a `NULL` list or of a list of typed `NULL`s: `SELECT id, (NULL::DATE[])[1] AS o FROM t` | DuckDB, Polars, Spark | [#6591](https://github.com/AlexanderNenninger/sverify/issues/6591) |
| Casts a computed integer to the type it already has in DuckDB, `INTEGER` or narrower: over `SMALLINT` columns, `CAST(COALESCE(a, b) AS SMALLINT)` or `CAST(max(a) AS SMALLINT)`, but not `CAST(COALESCE(a, b) AS INTEGER)` | DuckDB, Polars, Spark | [#6447](https://github.com/AlexanderNenninger/sverify/issues/6447) |
| An `sv.sql` step over a table with a `STRUCT` column, or a map with struct values, that the query never names | Polars | [#6516](https://github.com/AlexanderNenninger/sverify/issues/6516) |
| Any step, also one in Ibis, over a table with a list of structs that the query never names | Polars | [#6516](https://github.com/AlexanderNenninger/sverify/issues/6516) |

That refresh reads the node's sources in full and writes its table in full, so plan for its run
time. In `report.output`, the key `CAST(a AS BIGINT)` of the first row changes from the narrow type
to `BIGINT`.

Where the sources no longer give all the rows a table holds, such as a source that purges its old
rows, the refresh raises `SinkKept` and deletes nothing. It does so at every later refresh too.
Write such a node to a new sink, and keep the old one as the record of the earlier rows.
