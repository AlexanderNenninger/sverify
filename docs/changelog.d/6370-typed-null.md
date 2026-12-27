### A `NULL` with a type keeps it

- `CAST(NULL AS DATE) + 1` was written as a `TIMESTAMP`, and in a `UNION` or a `CASE` it turned the dates beside it into timestamps. It is a `DATE` now, as in DuckDB.
- `CAST(NULL AS VARCHAR[])`, a `NULL` of any other list type, of `TIMESTAMPTZ` and of `TIMESTAMP_NS` was written without its type, so a table stored from it had a column of DuckDB's type `"NULL"`.
- A `NULL` of a struct type is refused when the SQL is written, as struct columns are ([#6370](https://github.com/AlexanderNenninger/sverify/issues/6370)).
