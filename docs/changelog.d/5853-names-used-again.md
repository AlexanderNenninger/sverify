### An Iceberg column name used again is found after the metadata is cleaned up

If a column name of an Iceberg table is given to another column, a node over the table is computed again. sverify saw
this from the earlier schemas in the table's metadata, and a clean-up can remove those that no snapshot was written
with. A node could then keep the old column's values, with no message. This took a rename, a refresh, the name given to
another column and a clean-up, with the snapshot that the refresh read still there
([#5853](https://github.com/AlexanderNenninger/sverify/issues/5853)).

A source now remembers which column each name stood for, and a `DeltaSink` or `IcebergSink` keeps it beside its record
where the table may lose it. If you know of such a table, write the node to a new sink: sverify doesn't look for rows
that an earlier release stored.
