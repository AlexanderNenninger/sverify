### A NULL list of structs in an Iceberg table

pyiceberg 0.12.0 turns a `NULL` list of structs, or a `NULL` map with struct values, into an
empty one, both when it writes and when it reads
([#5794](https://github.com/AlexanderNenninger/sverify/issues/5794)). So on Polars an
`IcebergSink` stored `[]` where the node had `NULL`, and a node over an `IcebergSource` could
compute from `[]` where the file had `NULL`, with no warning. 0.13.1 and earlier releases
don't have this fix. DuckDB and Spark run no node that reads such a column.

sverify now refuses instead, with an error that names the column:

- An `IcebergSink` refuses rows with such a `NULL` before it writes anything. Filter the
  rows out in the query, or use a `DeltaSink`, which keeps the `NULL`.
- A node that reads such a column of an `IcebergSource` is refused if a data file it needs holds
  a `NULL` there, even in a deleted row. An aggregate or a `DISTINCT` over the table counts as
  reading every column. Store a node that selects the other columns, and aggregate over that
  one. A node that only selects, filters or joins the other columns goes on, but on Polars it stops at a
  change that deletes a row with such a `NULL`, as in 0.13. Tables without such a `NULL` aren't affected. Polars reads the files of most tables itself and keeps the
  `NULL`, so a node can load such a table and then stop at the first change whose files hold
  such a `NULL`.

The refusal ends by itself once you install a pyiceberg release with the fixes, which are on its
main branch. Nodes over an Iceberg table with such a column are computed again once. Rows
that an `IcebergSink` stored as `[]` stay as they are: write the node to a new sink to correct
them.
