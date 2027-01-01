### Wrong rows from a `proved` SQL step read through Ibis

A transform that uses `sv.sql(query, tables=…)` could be `proved` and return wrong rows, on your own connection and on `sv.connect()`, since 0.2.0 ([#6987](https://github.com/AlexanderNenninger/sverify/issues/6987)). It happened where you read its result as an Ibis table, such as with `.to_pyarrow()` or `.execute()`:

- The query has a CTE that reads an input, and the database has a table of that input's name. `WITH x AS (SELECT k FROM orders) SELECT k FROM x` over a filtered `orders` returned the rows of the unfiltered table. Without a table of that name, the query failed with "Table with name … does not exist".
- An input has the name of another input's table, as in `tables={"u": s, "s": u}`. Both names read the same table.
- The query names the input with its schema, as in `FROM main.orders` for `tables={"orders": x}`. It read the database's `orders`.

Each name now reads its own input. `Report.run`, `to_sql` and the nodes of a pipeline run the proved plan and returned the right rows. A source whose function reads such a result through Ibis took in the wrong ones.

Some steps that failed now run: a CTE over an input whose name no table has, a CTE named after an input, an input whose name needs quotes or has a schema, and, on SQLite, an input named after its own table.
