### Fixed

- sverify-dbt: a dbt test whose bound has an `AND` or `OR` of its own could be reported as proved
  although it fails. For `dbt_utils.accepted_range` with `min_value: "0 or m > 5"`, dbt's query
  negates only `n >= 0`. Such a test now stays with dbt; put the bound in parentheses if you mean
  it as one value. `expect_column_value_lengths_to_equal` and `…_to_be_between` of
  dbt-expectations no longer pass every row with a `NULL` if the bound has an operator that can
  fail it ([#6974](https://github.com/AlexanderNenninger/sverify/issues/6974)).
- sverify-dbt: a dbt test on DuckDB stays with dbt if its SQL text closes a parenthesis it didn't
  open, such as `expression: "c = 1) or (m > 5"`. It could be reported as proved although it fails
  ([#6974](https://github.com/AlexanderNenninger/sverify/issues/6974)).
