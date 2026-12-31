### Fixed

- `dialect="snowflake"`: `a = b IS NULL` without parentheses is refused. It was read as
  `a = (b IS NULL)`, where standard SQL reads `(a = b) IS NULL` and Snowflake's documentation
  doesn't say. The same goes for `IS NOT NULL`, `IS TRUE` and `IS DISTINCT FROM` beside a
  comparison. Write the parentheses that you mean
  ([#6920](https://github.com/AlexanderNenninger/sverify/issues/6920)).
- sverify-dbt: a dbt test on Snowflake or Spark whose argument or `where` has comparisons beside
  each other without parentheses, such as `a = b is null` or `a = b in (true)`, stays with dbt.
  It could be proved under a reading that the engine doesn't have
  ([#6920](https://github.com/AlexanderNenninger/sverify/issues/6920)).
