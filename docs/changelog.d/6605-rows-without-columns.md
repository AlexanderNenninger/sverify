### Counts of a table with only struct, map or binary columns on Polars

On Polars, an Ibis query that used no column of a table lost the table's rows if every column of the
table was a struct, a map or binary ([#6605](https://github.com/AlexanderNenninger/sverify/issues/6605)):
`t.count()` gave 0, `t.select(k=ibis.literal(1))` gave no rows, and a join with such a table gave none
either. SQL queries, and tables with a column of another type, were right. DuckDB and Spark refuse
such a query. 0.13.1 has this bug too. Now the rows are kept.

A stored table isn't computed again by the upgrade. If Polars stored a wrong count, it stays until a
source of the node next changes; the refresh after that corrects the table. To have it right at once,
write the node to a new sink. Don't delete the old table: it can hold final time buckets that its
source no longer has, and its quarantine table can hold the only copy of a row.
