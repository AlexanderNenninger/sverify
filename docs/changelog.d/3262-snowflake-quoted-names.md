### Snowflake SQL: quoted names in lower case

sverify reads a quoted name that isn't in upper case, such as `SELECT "id" AS customer FROM raw`, and keeps it apart from `id`, which is `ID` to Snowflake. Until now it refused each query with one that named a table's column ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). Two names that differ only in case are still refused, in a query and in the tables it reads.

In sverify-dbt, a test finds a model's column by the name dbt writes: a test of `id` is no longer proved of a column `"id"`, and a hard-coded `"Orders"` is no longer read as the source `ORDERS`.
