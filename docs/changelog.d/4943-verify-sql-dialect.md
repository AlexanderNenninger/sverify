### `sv.verify` takes a SQL string in any installed dialect

`sv.verify(sql, dialect="spark", tables={"orders": {"id": "BIGINT"}})` proves a query in
that dialect, with the type names in `tables` read as the dialect names them. The report is
the one `sv.sql(sql, dialect="spark", tables=...)` gives over those tables. The default stays
DuckDB's, and a SQL condition in `requires` or `ensures` is DuckDB's SQL beside any query.

`verify` of an OpenLineage `Query` reads its inputs' types by the query's dialect too: a
DuckDB query's `TIMESTAMP` column has no zone, where it was read as Spark's instant
([#4943](https://github.com/AlexanderNenninger/sverify/issues/4943)).
