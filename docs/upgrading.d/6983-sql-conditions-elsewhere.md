### SQL conditions on your own backend need their Ibis form, unless it is DuckDB

A transform called on a table of your own SQLite, Postgres or other non-DuckDB connection now raises `UnsupportedError` for a condition written as SQL that it has to check there, also a simple one such as `"n > 0"` ([#6983](https://github.com/AlexanderNenninger/sverify/issues/6983)). Write it in Ibis, as `lambda t: t.n > 0`, or read the tables into `sv.connect()`.
