### sverify-dbt: a contract on Spark keeps no NULL out

On Spark, sverify-dbt took the `not_null` and `primary_key` constraints of a table with an enforced contract as enforced, which dbt doesn't do for every table. dbt's `unique` test passes NULLs by, so the table could hold several, and a test of a model that reads it, such as at most one row per `id`, could be `proved` and skipped while `dbt build` fails it. Such a test is now proved only where the table's query is proved to give no NULL ([#6490](https://github.com/AlexanderNenninger/sverify/issues/6490)). DuckDB isn't affected.
