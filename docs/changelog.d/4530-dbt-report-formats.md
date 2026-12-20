### sverify-dbt's reports list project tests and keep model versions apart

- `sverify-dbt check --format github|sarif|junit` lists a test of no model, as a
  singular test, which already fails `--fail-on unproved`
  ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)).
- A JUnit report names the suite of a model version by its unique id, so
  versions that share a name no longer overwrite each other, and
  `CheckResult["name"]` raises when several models share it.
- A selector file that can't be written is the one outcome of `--selectors`
  (exit 8, no JSON before it).
- `sverify-dbt suggest` quotes a relation or column name that plain YAML would
  read as something else (`on`, `1e3`, `a: b`), and puts a suggested
  `expression_is_true` on the table, where dbt_utils would prefix a column's
  name to it under a column.
- `--selectors` prints the number of tests the selector holds, not of tests
  proved.
