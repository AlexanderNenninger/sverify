### A renamed field in nested lists of an Iceberg table

pyiceberg 0.12.0 finds a field by its name, not its id, if it is inside a list or map that is itself in a list
or map, such as `list<list<struct>>`, or in the key of a map
([#6578](https://github.com/AlexanderNenninger/sverify/issues/6578)). After a rename, a node on Polars
could read `NULL` from the files written before it, or another field's values if the old name was used
again, with no warning. `IcebergSink.maintain()` and `compact_every` could store those values in the sink's
table and remove the file with the right ones, if another writer had renamed the field. 0.13.1 and earlier
releases have this fault. DuckDB runs no node that reads such a column.

- A node that reads such a column is now refused, with an error that names the column and the file. Files
  written after the rename are read as before, and a node that only selects, filters or joins other columns goes on.
- A compaction leaves such files as they are, rewrites the others and warns with the names of those it left.
  It now does the same for a file with a `NULL` that pyiceberg loses
  ([#5794](https://github.com/AlexanderNenninger/sverify/issues/5794)).
- Nodes over an Iceberg table with a column of such a type are computed again once.

sverify can't find a table that an earlier release compacted this way. If a field inside such a column of a
sink's table was renamed, compare its values with the node's source, or write the node to a new sink.
