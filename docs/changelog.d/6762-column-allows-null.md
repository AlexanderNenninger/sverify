### A sink's column after its precondition is dropped

If a precondition or a guarantee that ruled a NULL out of a sink's column was dropped, the column stayed `NOT NULL`. The
first NULL then stopped every refresh ([#6762](https://github.com/AlexanderNenninger/sverify/issues/6762)). On DuckDB
with a Delta sink it was stored first, in the `NOT NULL` column, and a restart didn't help. The column now allows NULL
before such a row is written. To get a stopped Delta sink going, also on an earlier release, run
`DeltaTable(path).alter.drop_column_not_null(column)`: the next refresh goes on from the stored rows.
