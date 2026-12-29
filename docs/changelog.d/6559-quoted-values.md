### On Snowflake, sverify-dbt reads the names in `accepted_values` with `quote: false`

With `quote: false`, dbt writes the values into its query as SQL, so `'"id"'` names a column. sverify-dbt took it for the model's `ID`, another name in Snowflake, and could list the test as safe to skip though its query ends in an error. 0.13.0 has this bug. Now such a test is left to dbt, as is one of `dbt_utils.not_accepted_values` ([#6559](https://github.com/AlexanderNenninger/sverify/issues/6559)).
