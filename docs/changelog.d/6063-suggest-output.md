### `sverify-dbt suggest --output` is removed

`sverify-dbt suggest` prints its YAML, and the shell writes it to a file ([#6063](https://github.com/AlexanderNenninger/sverify/issues/6063)). `--output` and `-o` now stop with an error that says so.
