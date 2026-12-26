### `pip install sverify` brings no engine package

- A plain install verifies Ibis expressions. A query or condition written as SQL, and `report.to_sql`, need an engine's extra, such as `sverify[duckdb]`, and raise `EngineMissingError`, which names it, where none is installed ([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)).
- `sverify-polars`, `sverify-spark` and `sverify-snowflake` depend on `sverify-duckdb` without DuckDB itself, so SQL works with each of them as before. `sverify-dbt` depends on `sverify[duckdb]`.
- `semantics="duckdb"` needs `sverify-duckdb`, as the other engines' semantics need their packages. Without it, `verify` proved plans that DuckDB's profile refuses, such as `round(x, 1)` of a double ([#6015](https://github.com/AlexanderNenninger/sverify/issues/6015)).
- The check action's `extras` default to `duckdb`.
