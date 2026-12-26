### A source's first read is read once

A source of your own, or `from_frame`, that returns a record batch reader, or an Arrow stream, from its first `read()` and declares no `schema=` lost those rows: the schema was inferred by reading the data to its end, and the rows were then taken from nothing, while the cursor moved on
([#5728](https://github.com/AlexanderNenninger/sverify/issues/5728)). The first batch is now read once, for the schema and the rows alike.

A table that an earlier release stored from such a source may lack the rows of that first batch. To check it, refresh with `refresh(audit=True)` after a restart: the first audited refresh compares what the sink stored with the source's table.
