### A struct column nobody reads no longer stops a refresh on Spark

On Spark, a `GROUP BY`, `SELECT DISTINCT`, `count(*)`, outer join, window function or `IN` stopped with `TypeError: no Spark type for struct<…>` if the source handed over its rows as an Arrow table with a struct column that the query never names ([#6568](https://github.com/AlexanderNenninger/sverify/issues/6568)). Where every value of the struct was NULL, a refresh after a delete stopped instead. Both now run.
