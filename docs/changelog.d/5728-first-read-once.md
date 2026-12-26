### A source's first read is read once

A source of your own, or `from_frame`, that returns a record batch reader, or an Arrow stream, from its first `read()` and declares no `schema=` lost those rows: the schema was inferred by reading the data to its end, and the rows were then taken from nothing, while the cursor moved on
([#5728](https://github.com/AlexanderNenninger/sverify/issues/5728)). The first batch is now read once, for the schema and the rows alike.

A table that an earlier release stored from such a source may lack the rows of that first batch, and a restart doesn't repair it. To check it, refresh with `refresh(audit=True)`: the audit compares the batches the sink stored with the source's table read again in full, and stops with an `AuditError` where they differ.

To repair a table, declare `schema=` on the source. A source without `restore` then recomputes all its rows after a restart on the same sink. A source with `restore` resumes from the sink's record, so write the node to a new sink instead and keep the old table as the record.
