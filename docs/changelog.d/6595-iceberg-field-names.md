### An Iceberg sink and a nested field whose name isn't plain

On Polars, an `IcebergSink` stored `NULL` for a struct field inside nested lists or maps, such as
`list<list<struct>>`, or in the key of a map, if the field's name has a character that isn't a letter, digit or
underscore, or starts with a digit, such as `first-name`
([#6595](https://github.com/AlexanderNenninger/sverify/issues/6595)). pyiceberg 0.12.0 changes such a name in
the file, and then doesn't find the field. 0.13.0 has this fault.

- Such a sink is now refused at the node's next refresh, before anything is written, whether the source changed
  or not. The column's type decides, so a column with only `NULL`s is refused too. A pyiceberg release with the
  fix ends the refusal.
- Write the node to a `DeltaSink`. Or leave the column out, or rename the field in the source, and write the
  node to a new Iceberg table.
- `IcebergSink.maintain()` stored the same `NULL`s over right values if another writer had written such a column to
  the sink's table. It now leaves the files of such a table as they are, and warns with their names.
- A table that an earlier release wrote keeps its `NULL`s until you write it anew. The right values are in the
  node's source.
- A node whose result has such a column is computed again once, also with a `DeltaSink`.
