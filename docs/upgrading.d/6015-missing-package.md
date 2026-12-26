Install the package of each engine your calls name
([#6015](https://github.com/AlexanderNenninger/sverify/issues/6015)). Where it
is missing, `semantics="duckdb"` and an Ibis table bound to a DuckDB, Polars or
Snowflake backend now raise `sverify.errors.EngineMissingError`:

```bash
pip install sverify-duckdb
```

`sverify-duckdb` installs without DuckDB itself, so a CI machine that runs no
queries can still check plans under DuckDB's rules. Unbound Ibis tables
(`ibis.table(...)`) under the portable semantics need no engine package.
