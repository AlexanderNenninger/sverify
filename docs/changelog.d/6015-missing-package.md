### A missing engine package is an error

- A call that names an engine whose package is not installed raises `EngineMissingError`, which names what to install, before it writes or checks a plan ([#6015](https://github.com/AlexanderNenninger/sverify/issues/6015)). Without `sverify-duckdb`, `verify(..., semantics="duckdb")` left out the refusals that DuckDB's package holds, and proved `round(x, 1)` of a double.
- An Ibis table bound to a DuckDB, Polars or Snowflake backend needs that engine's package too. Only the package knows the column types that Ibis hides, such as a DuckDB `ENUM`, which Ibis reads as a string.
- `sverify.ibis_substrait.to_substrait_json(..., semantics="polars")` raises without `sverify-polars`, where it wrote another plan for `//` and `%`.
