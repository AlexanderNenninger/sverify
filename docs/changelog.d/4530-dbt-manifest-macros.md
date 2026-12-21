### sverify-dbt: fewer proofs from what the manifest leaves out

`sverify-dbt check` no longer excludes or assumes a test where dbt runs something else than the check reads ([#4530](https://github.com/AlexanderNenninger/sverify/issues/4530)):

- A project macro that overrides `get_test_sql`, `get_where_subquery`, `get_limit_subquery_sql` or the test materialization leaves every generic test unread.
- A model whose materialization the project or a package overrides keeps its tests in `dbt build`.
- A model that reads a source by its relation name, without `source()`, keeps its proved tests in `dbt build`, since a build of the model alone does not run the source's tests.
- A seed's `catalog.json` that lists other columns than its CSV, and a `column_types` key that differs in case from the CSV's column, no longer type the seed.
- Two inputs that differ only in letter case (`A.csv` and `a.csv`) refuse the model.
- An ephemeral model's enforced contract is listed as refused, and a singular test that reads no model is listed under the project's tests.
- A condition with types that do not compare, or a schema test with a malformed argument, skips that test and no longer ends the check.
- An empty `--selectors` file selects no model of the name `sverify_dbt_nothing_proved`.
- The GitHub Action compiles with `--full-refresh`.
