### Snowflake SQL: `DAYOFWEEK`, `WEEK` and `DATE_TRUNC` to a week

sverify reads `DAYOFWEEK`, `WEEK`, `WEEKISO` and `DATE_TRUNC('WEEK', d)` of a `DATE` in Snowflake SQL ([#6827](https://github.com/AlexanderNenninger/sverify/issues/6827)). They mean what Snowflake's defaults say: Sunday is day 0, `WEEK` is the ISO week, and a week starts on Monday.

The session parameters [`WEEK_START`](https://docs.snowflake.com/en/sql-reference/parameters#week-start) and [`WEEK_OF_YEAR_POLICY`](https://docs.snowflake.com/en/sql-reference/parameters#week-of-year-policy) change that. The report names both among what the reading assumes, a run checks them, and sverify-dbt refuses the models of a project whose hooks change one. Of a timestamp these functions are still refused: cast it to `DATE`.
