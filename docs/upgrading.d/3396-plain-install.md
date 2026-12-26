`pip install sverify` no longer brings `sverify-duckdb`, which reads SQL
([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)). If you
use DuckDB, or write a query or a condition as SQL, upgrade with the extra:

```bash
pip install -U 'sverify[duckdb]'
```

Name the extra in your `requirements.txt` or `pyproject.toml` too. Without it,
`sv.sql`, a SQL query given to `verify`, a condition such as `"amount > 0"`,
`semantics="duckdb"` and `report.to_sql` raise `EngineMissingError`, an `ImportError` that says what to
install. `pip install -U sverify` alone leaves the old `sverify-duckdb`
installed, and `pip check` fails.

Nothing changes for:

- Ibis expressions with Ibis conditions under the portable semantics, which
  verify in the plain install;
- `sverify[polars]`, `sverify[spark]`, `sverify[snowflake]` and `sverify-dbt`,
  whose usual install commands still bring the reader for SQL.

`sverify.odcs.read` works in the plain install. The rules it reads are SQL
conditions, so verifying with them needs `sverify[duckdb]`.

If you pass `extras` to the check action, such as `extras: delta`, and your
pipelines use SQL, add `duckdb`: `extras: duckdb,delta`.
