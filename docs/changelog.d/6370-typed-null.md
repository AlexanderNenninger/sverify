### A `NULL` with a type keeps it in more places

- `CAST(NULL AS DATE) + 1` was written as a `TIMESTAMP`, and in a `UNION` or a `CASE` it turned the dates beside it into timestamps. It is a `DATE` now, as in DuckDB.
- A `NULL` of a list type (`CAST(NULL AS VARCHAR[])`), and from Ibis one of a UTC timestamp or a timestamp in nanoseconds, was written without its type, so a table stored from it had a column of DuckDB's type `"NULL"` ([#6370](https://github.com/AlexanderNenninger/sverify/issues/6370)).
- Where the engine's SQL writer doesn't have the type, `to_sql` now refuses such a `NULL`, as it does a column of that type: a struct and a list of structs on every engine, a timestamp in nanoseconds on Spark, and a list, a UTC timestamp and a timestamp in nanoseconds on Snowflake.
- So `SELECT NULL::ROW(i BIGINT, j VARCHAR)` no longer runs. It returned `NULL`, in a column that had lost its struct type.
