### A struct column nobody reads no longer stops a refresh on Spark

On Spark, a `GROUP BY`, `SELECT DISTINCT`, `count(*)`, outer join, window function or `IN` stopped with `TypeError: no Spark type for struct<…>` if the source handed over its rows as an Arrow table with a struct column that the query never names ([#6568](https://github.com/AlexanderNenninger/sverify/issues/6568)). Where every value of the struct was `NULL`, an audited refresh after a delete stopped instead. Both now run.

On every engine, sverify's own copy of a source's rows now leaves out such a column for these steps too, as it already did for filters and joins. So the copy is smaller, and a delete finds its row by the other columns: a change feed that is wrong only in a column nobody reads is no longer refused with `no such row`. The results don't change.

With `on_violation="quarantine"`, sverify's copy keeps every column, so Spark still can't run a node over such a source. It now stops at the first refresh with an error that names the column and the ways out, instead of the bare `TypeError` ([#6587](https://github.com/AlexanderNenninger/sverify/issues/6587)). A struct whose values are all `NULL` is refused too. `StaticSource` isn't affected.
