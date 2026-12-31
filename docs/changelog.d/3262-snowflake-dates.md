### Snowflake SQL: `DATE_TRUNC`, `DATEDIFF` in days and date parts

sverify reads these date functions in Snowflake SQL ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). Until now each one refused the query, and in sverify-dbt the whole model and the models that read it:

- `DATE_TRUNC` of a `DATE` to a month, and of a `TIMESTAMP_NTZ(6)` from a second to a year.
- `DATEDIFF` in days of two dates.
- `MONTH`, `DAY`, `DAYOFYEAR` and `DAYOFWEEKISO`, and of a timestamp also `QUARTER`, `HOUR`, `MINUTE` and `SECOND`.

`DATE_TRUNC` to a week, `DATEDIFF` in months or years, `EXTRACT` and `DATE_PART` are still refused by name. So is each function of a `TIMESTAMP_NTZ` column without a precision, `YEAR` and a cast to `DATE` included, because such a column has nanoseconds. The message now says so, and that a `DATE` or a `TIMESTAMP_NTZ(6)` column is read.
