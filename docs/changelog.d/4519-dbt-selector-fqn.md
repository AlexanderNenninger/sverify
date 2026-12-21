### sverify-dbt's selector leaves out a test name shared with an unproved test

The selector written by `sverify-dbt check --selectors` names a test's fqn only when every test dbt would select by it is proved, so `dbt build --exclude selector:sverify_proved` no longer skips an unproved test of the same name ([#4519](https://github.com/AlexanderNenninger/sverify/issues/4519)).
