### A query over a column of a type sverify can't read no longer reads another column instead

sverify leaves out a column that the query doesn't mention when a plan can't hold its type, such as `UUID`, `STRUCT` or `INTERVAL`. Three kinds of query do read such a column, and were `proved` with wrong rows ([#6382](https://github.com/AlexanderNenninger/sverify/issues/6382)):

- A column list over a table or a join in parentheses, `FROM z r(x, y, w)`: the list's later names each read the next column.
- A `NATURAL JOIN`: the join lost that key.
- A name written in another case, such as `U` for a column `u`: in a subquery it read a column `u` of the query around it.

sverify keeps the column now. It refuses a query over a type it can't read and names the column. Such a column list or a `NATURAL JOIN` over a table with such a column is refused also where it doesn't read that column. Name the columns you need in a subquery, and write `JOIN … USING` for a `NATURAL JOIN`.

With a `STRUCT` column, a column list and a `NATURAL JOIN` are proved and give the right rows on Polars. DuckDB refuses to run them ([#94](https://github.com/AlexanderNenninger/sverify/issues/94)).
