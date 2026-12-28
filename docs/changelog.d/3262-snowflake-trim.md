### Snowflake SQL: `TRIM`, `LTRIM` and `RTRIM`

sverify reads `TRIM`, `LTRIM` and `RTRIM` in Snowflake SQL. Until now it refused the query, and in sverify-dbt the whole model ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)).

- Without a second argument they remove spaces only, as Snowflake does: a tab stays.
- The characters to remove have to be a constant, as in `LTRIM(code, '0')`.
- Under `COALESCE` a trimmed text may also be a later argument.
