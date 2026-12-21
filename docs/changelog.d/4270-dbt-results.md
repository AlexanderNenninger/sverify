### sverify-dbt reports only what the check proved

These fixes stop sverify-dbt and the GitHub Action from reporting tests as
proved or passing when they are not
([#4270](https://github.com/AlexanderNenninger/sverify/issues/4270)):

- `CheckResult.to_dict()` without an exit now gives the exit
  `sverify-dbt check` returns, so a project with a contract error is no
  longer `"proved"`.
- `--memory-limit` now limits the DuckDB database sverify-dbt describes the
  models in. Running out of memory there exits 5 rather than refusing the
  model.
- The GitHub Action counts a selectors file only when this check wrote it,
  so a timed-out check no longer reports an earlier check's proved tests.
- The docs of `proved_tests` and of the package say which tests `dbt build`
  may skip: `skippable`, not every proved test.
