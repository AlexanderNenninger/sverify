### `sverify check` refuses what it cannot honour and leaves nothing behind

`sverify check` of a dbt project now refuses `--fix`, `--diff`, `--against-sink`,
`--require-proved`, the `.sql` options and a `:<node>` with a usage error,
instead of dropping them. `--memory-limit` takes a whole number and a unit
(`2GB`, `512MB`), which is what DuckDB and Spark both read: `1.5GB` and `512B`
are a usage error. `--timeout nan` is a usage error and `--timeout inf` has no
limit. A call of `main` puts `SVERIFY_MEMORY_LIMIT` and DuckDB's `memory_limit`
back as it found them, and a budget inside another leaves the outer one's timer
running. `--dialect ""` is no longer the default dialect, a schema file may name
`Orders` for `FROM orders`, a finding of a transform defined in another file has
no line, a transform with keyword-only parameters and declared `schemas` is
checked, and a `refresh()` from a worker thread is refused while `check` imports
the file (#4502).
