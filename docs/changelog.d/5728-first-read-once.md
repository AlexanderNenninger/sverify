### A source's first read is read once

A source of your own that returns a record batch reader, or an Arrow stream, from its first `read()` and declares no `schema=` lost those rows: the schema was inferred by reading the data to its end, and the rows were then taken from nothing, while the cursor moved on
([#5728](https://github.com/AlexanderNenninger/sverify/issues/5728)). The first batch is now read once, for the schema and the rows alike. `from_frame` with a reader read the batch again at each restart and stored nothing wrong.

A table that an earlier release stored from such a source may lack the rows of that first batch. To check it, refresh with `refresh(audit=True)`: the audit compares the source's batches with its table read again, and stops with an `AuditError` where they differ. A source without `restore` is computed again at its next restart after the upgrade, with no change on your side. A source with `restore` resumes from the sink's record, so write its node to a new sink and keep the old table as the record.
