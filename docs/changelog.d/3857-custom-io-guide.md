### Docs: writing your own sources and sinks

[Writing your own sources and sinks](how-to-custom-io.md) shows a source (`read(since)`, `restore(cursor)`) and a sink (`write(change)`, `contract()`) of your own in a job that runs. It covers the batch kinds and cursors, what the report assumes and how `refresh(audit=True)` checks it, `from_query`, `from_frame`, `from_files` and `sink_from`, exactly-once writes and `keeps_retired`, resuming after a restart, and credentials. The section in [Delta Lake and Iceberg](how-to-table-formats.md) now points to it.
