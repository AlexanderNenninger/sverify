### A Delta table on S3 is read whatever its partition values hold

Where a text partition value of a Delta table on S3 held a space, `ü`, `+`, `%` or another character that a path percent-encodes, each refresh stopped with `HTTP Error: HTTP HEAD error checking 's3://…' (HTTP 404 Not Found)` ([#6300](https://github.com/AlexanderNenninger/sverify/issues/6300)). The table is read now, as one on a local disk was. No stored rows were wrong. A file or folder on S3 whose name holds `*` or `[` is no longer read as a pattern either.
