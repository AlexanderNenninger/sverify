### Text columns with a collation are refused on your own connection

A transform called on a table of your own Ibis connection now raises `UnsupportedError` where a text column that it uses has a collation other than the binary one, or where the session has one, as with DuckDB's `default_collation` ([#6984](https://github.com/AlexanderNenninger/sverify/issues/6984)). A database whose default collation sorts as a language does, as Postgres often has, is refused for every text column. `check_requires=False` doesn't skip this. Declare the column without the collation, or read the table into `sv.connect()`. Each call on a table with text columns runs one more small query.

In a DuckDB project, `sverify-dbt check` now refuses every model where a hook changes one of the settings that it reads the SQL under, such as `default_collation` or `integer_division`, and a model whose input declares a column with a collation.
