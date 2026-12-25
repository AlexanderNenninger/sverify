### DuckDB's database is in `sverify-duckdb`

An engine plugin's `Store` has four new optional methods: `content_digest`,
`filter_rows`, `memory_limit_error` and `holds`. Sverify asks the engine for what
it did in DuckDB itself before: a digest of a source's rows, a source's `where`,
and whether an error means that memory ran out. `assert_store` checks the first
two. Nothing changes for DuckDB, Polars and Spark
([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)).
