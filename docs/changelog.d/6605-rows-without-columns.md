### Counts of a table with only struct, map or binary columns on Polars

On Polars, an Ibis query that used no column of its table lost the rows if every column was a
struct, a map or binary ([#6605](https://github.com/AlexanderNenninger/sverify/issues/6605)):
`t.count()` gave 0, `t.select(k=ibis.literal(1))` gave no rows, and a count after `limit` or `filter`
gave 0. SQL queries, and tables with a column of another type, were right. DuckDB and Spark refuse
such a query.

Such a node is computed again once at its first refresh on Polars.
