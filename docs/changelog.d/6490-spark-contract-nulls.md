### sverify-dbt: a contract on Spark keeps no NULL out

On Spark, sverify-dbt took the `not_null` and `primary_key` constraints of a table with an enforced contract as enforced. dbt creates such a table without them, so a model that reads it could have a `not_null` test `proved`, and skipped, while `dbt build` fails it. Such a test is now proved only where the table's query is proved to give no NULL ([#6490](https://github.com/AlexanderNenninger/sverify/issues/6490)). DuckDB isn't affected.
