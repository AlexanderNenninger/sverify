### Fixed: a column named `$id`, `@id` or `:id` is no longer read as `id`

A SQL query over a table with both `id` and `$id` lost a column: `SELECT * FROM z` was `proved`, and its result had `id` alone ([#6359](https://github.com/AlexanderNenninger/sverify/issues/6359)). SQLGlot parsed each column name in the schema as SQL, and read `$id`, `@id`, `:id`, `"id"`, `'id'` and `id;` as `id`. The query keeps both columns now, in every dialect that sverify reads. 0.12.2 and earlier have the fault: if a table has two such columns, verify the queries that read it with `*` again.

- A query that names such a column, and a condition in SQL on its table, were refused with `could not be resolved` or `unknown column`. Both are read now.
- In `sv.sql`, an input named `main.$o` was taken for the table `main.o`, so a query of `main.o` read it. It is its own table now, and `main.o` is refused unless you declare it.
- The advice to declare a key names the column as the table does: `sv.unique('$id')`, not `sv.unique('id')`.
- The key of a `JOIN … USING` or a `NATURAL JOIN` keeps the case of its column's name, as in DuckDB: `Zq`, not `zq`. A contract or a sink on such a query sees the column under its own name now.
