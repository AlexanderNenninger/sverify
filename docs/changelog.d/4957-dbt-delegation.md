### `sverify check` runs sverify-dbt with its own interpreter

A dbt project in `sverify check` is checked by the `sverify-dbt` this interpreter imports, no longer the one first on `PATH`, which could be another release. Under `--format json`, a dbt check that leaves no JSON document agreeing with its exit status becomes an error document of its target, and the other targets still run ([#4957](https://github.com/AlexanderNenninger/sverify/issues/4957)).
