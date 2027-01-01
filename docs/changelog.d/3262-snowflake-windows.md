### Snowflake SQL: `RANK`, running sums and more window functions

sverify reads these window functions in Snowflake SQL ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). Until now each one refused the query, and in sverify-dbt the whole model and the models that read it:

- `RANK` and `DENSE_RANK`, also in `QUALIFY`.
- `COUNT`, `SUM`, `MIN` and `MAX` over a partition, or with an `ORDER BY` and a `ROWS` frame.
- `FIRST_VALUE` and `LAST_VALUE`. Without a frame, Snowflake takes the whole partition, so `LAST_VALUE` is its last value and not the current row's.

`RANGE` frames, `AVG` and `NTILE` over a window, `IGNORE NULLS`, and `SUM` over a window of a column of more than 19 digits, such as an `INTEGER`, are still refused by name. In sverify-dbt, a test that depends on a `SUM` over a window is proved only where an `accepted_range` on the column and a row count test on its table bound the sum ([details](dbt-reference.md#what-is-read)).
