### Fixed

- sverify-dbt: a bound of a dbt test, such as `min_value: "m is null"`, is read together with the
  column that dbt writes before it. On Snowflake, `n >= m is null` stays with dbt, as
  `a = b is null` does. The same goes for `value` of `expect_column_value_lengths_to_equal`, which
  is now read in the adapter's dialect
  ([#6928](https://github.com/AlexanderNenninger/sverify/issues/6928)).
- `dialect="snowflake"`: `n BETWEEN 1 AND m IS NULL` and `s LIKE 'x' IS NULL` without parentheses
  are refused, since Snowflake's documentation doesn't say what the `IS` takes. So is the first in
  a dbt test's argument on Snowflake or Spark
  ([#6931](https://github.com/AlexanderNenninger/sverify/issues/6931)).
