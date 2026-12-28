### Snowflake SQL: `DATEADD` of days, `LAG` and `LEAD`

sverify reads `LAG` and `LEAD` in Snowflake SQL, and `DATEADD(DAY, n, d)` of a `DATE` and a constant number of days ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). It refuses another unit, a timestamp, and `IGNORE NULLS` by name.
