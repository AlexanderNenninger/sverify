### sverify-dbt: a contract's NOT NULL counts only where dbt enforces it

sverify-dbt took the `not_null` and `primary_key` constraints of a table with an enforced contract as enforced. dbt doesn't enforce all of them:

- A `not_null` stated on the model, with `columns`, is left out of the table's DDL on every adapter, DuckDB included.
- On Spark, dbt builds a Parquet table with a NULL under each form of the two constraints.

On Snowflake, sverify-dbt now trusts only a `not_null` stated on the column.

dbt's `unique` test passes NULLs by, so such a table could hold several, and a `unique_combination_of_columns` test of a model that reads it could be `proved` and skipped while `dbt build` fails it. It is now proved only where the table's query is proved to give no NULL. State `not_null` on the column to keep the proof on DuckDB ([#6490](https://github.com/AlexanderNenninger/sverify/issues/6490)).
