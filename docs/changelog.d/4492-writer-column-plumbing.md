### Written SQL reads only columns it defines

Three cases where written SQL read a column wrongly now run:
- A sorted top-N at the root under `rows="multiset"`.
- `COUNT(x)` beside `SUM(DISTINCT x)` on Spark.
- A variance beside a DISTINCT sum on Snowflake.

([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492))
