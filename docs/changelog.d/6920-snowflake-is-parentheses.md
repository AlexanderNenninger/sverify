### Fixed

- `dialect="snowflake"`: `a = b IS NULL` without parentheses is refused. It was read as
  `a = (b IS NULL)`, where standard SQL reads `(a = b) IS NULL` and Snowflake's documentation
  doesn't say. The same goes for `IS NOT NULL`, `IS TRUE` and `IS DISTINCT FROM` beside a
  comparison, and for the arguments of a dbt test on Snowflake, such as
  `expression_is_true`. Write the parentheses that you mean
  ([#6920](https://github.com/AlexanderNenninger/sverify/issues/6920)).
