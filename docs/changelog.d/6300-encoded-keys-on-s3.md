### A Delta table on S3 is read whatever its partition values hold

Where a text partition value of a Delta table on S3 held a space, `ü`, `+`, `%` or another character that a path percent-encodes, each refresh stopped with `HTTP Error: HTTP HEAD error checking 's3://…' (HTTP 404 Not Found)` ([#6300](https://github.com/AlexanderNenninger/sverify/issues/6300)). The table is read now, as one on a local disk was. No stored rows were wrong.

### A folder named with `*` or `?` is no pattern

A table in a folder whose name holds `*` or `?` was read with the rows of every other folder that the name matches as a pattern. With a Delta table in `lake?` and a copy of it in `lake2`, a node over the first stored each row twice, on DuckDB and Polars, without an error. Release 0.12.1 does so too. Each file is read by its own name now ([#6338](https://github.com/AlexanderNenninger/sverify/issues/6338)). A refresh with `audit=True` reports a table that already holds such rows, with an `AuditError`. Write the node to a new sink then.
