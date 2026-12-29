### Snowflake SQL: `UPPER` and `LOWER`

sverify reads `UPPER` and `LOWER` in Snowflake SQL. Until now it refused the query, and in sverify-dbt the whole model and the models that read it ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)).

- sverify's profile of Snowflake doesn't state the character they give for each letter yet. So sverify-dbt proves no test of a model that uses one, and `dbt build` runs them all. The models after it are checked as usual, from its tests.
- `Report.to_sql` still refuses to write them for Snowflake, but for a constant.

### sverify-dbt: no counterexample where the engine's own value is open

On Spark and Snowflake, where the engine's profile leaves an option open that a model reads, sverify-dbt no longer shows a counterexample for the model's unproved tests. sverify found it with the portable semantics, and the engine may compute other rows. Such a test now has the reason `profile_open`, unless a source test would help it.
