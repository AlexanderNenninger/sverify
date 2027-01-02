### Snowflake SQL: `DATE_PART`, `TO_DATE`, `ABS`, `EQUAL_NULL` and constants with a type

sverify reads these in Snowflake SQL ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). Until now each one refused the query, and in sverify-dbt the whole model:

- `DATE_PART('month', d)` and `EXTRACT(month FROM d)`, for the parts that have a function sverify reads, under each name that Snowflake gives them. Other parts, such as `epoch_second`, are refused by name.
- `TO_DATE(x)` and `DATE(x)` of a date or a timestamp, and of a constant `YYYY-MM-DD`. A text column and a format are still refused.
- `COALESCE(d, '2999-12-31'::DATE)` and `COALESCE(d, CURRENT_DATE)`. Such a later argument can't raise.
- `NULL::VARCHAR(n)`, and a constant of at most `n` characters as `VARCHAR(n)` or `CHAR(n)`. A longer constant raises in Snowflake, and is refused, as a column cast to such a type is.
- `ABS` of an integer or a decimal.
- `EQUAL_NULL(a, b)` and `a IS [NOT] DISTINCT FROM b`, of anything but a `FLOAT`.
