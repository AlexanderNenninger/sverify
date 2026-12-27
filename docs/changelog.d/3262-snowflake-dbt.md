### sverify-dbt checks Snowflake projects

sverify-dbt reads dbt-snowflake projects where `sverify-snowflake` is installed ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). It connects to no account. dbt's catalog lists a Snowflake number without its precision and scale, so write them in the YAML (`data_type: number(12,2)`). A model that uses a column without them is refused by the column's name, and [the reference](dbt-reference.md#snowflake-projects) has a query that prints the YAML. The Snowflake SQL that sverify reads is still small, so expect many refused models.

- On Spark and Snowflake, a dbt test whose condition the engine's SQL front-end refuses is no longer checked, and dbt runs it as before.
- On Spark and Snowflake, a project with a hook that changes a setting sverify assumes is refused, such as `SET spark.sql.ansi.enabled = false`.
- `sv.verify` reads a Snowflake query from an OpenLineage event. `Upstream.schema` gives a Snowflake `NUMBER` without precision and scale as `unknown`, where it was `decimal(38, 0)`.
