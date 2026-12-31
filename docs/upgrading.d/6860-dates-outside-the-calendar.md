`dbt build` may run tests that `sverify_proved` left out before: those of each model that reads a date or timestamp column without a tested range ([#6860](https://github.com/AlexanderNenninger/sverify/issues/6860)). To skip them again, add the test that `sverify-dbt check` prints to each column it names, on the source, seed or model that has the column. For a `DATE`:

```yaml
data_tests:
  - dbt_utils.accepted_range: {arguments: {min_value: "date '0001-01-01'", max_value: "date '9999-12-31'"}}
```

The test needs the package dbt_utils. A narrower range that you already test counts too, if both ends are given. If the test fails, the table holds a date that the proofs don't cover, so let the model's tests run.
