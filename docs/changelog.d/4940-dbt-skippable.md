### sverify-dbt writes `skippable` for a proved test only

The JSON of `sverify-dbt check` set `skippable: true` on every test that did not have to run, a test it could not check included, so a tool that filtered on the flag could omit a test dbt must run. A test is `skippable` when it is proved and does not have to run, in `TestResult.skippable` and in the JSON ([#4940](https://github.com/AlexanderNenninger/sverify/issues/4940)).

A `TestResult` takes `must_run=True`, not `skippable=False`.
