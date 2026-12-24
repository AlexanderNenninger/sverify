### `sverify.testing.assert_store` tests an engine plugin's store

- `assert_store(store)` checks that a plugin's store groups, matches and reads rows as sverify's model does, on tables with NaN, -0.0, NULL and nested values and on Parquet files with deleted rows, renamed columns and partition values. It lists every operation that differs ([#5006](https://github.com/AlexanderNenninger/sverify/issues/5006)).
- Sverify skips a plugin that names a store and no runner, with a warning, since no refresh could run on it.
- `sv.connect("snowflake")` without Snowflake's connector says which extra to install, instead of raising `ModuleNotFoundError`.
