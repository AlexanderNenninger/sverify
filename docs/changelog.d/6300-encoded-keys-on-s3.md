### A Delta table on S3 is read whatever its partition values hold

Where a text partition value of a Delta table on S3 held a space, `ü`, `+`, `%` or another character that a path percent-encodes, each refresh stopped with `HTTP Error: HTTP HEAD error checking 's3://…' (HTTP 404 Not Found)` ([#6300](https://github.com/AlexanderNenninger/sverify/issues/6300)). The table is read now, as one on a local disk was. No stored rows were wrong.

DuckDB read a file whose name or folder holds `*`, `?` or `[` as a pattern, on a disk too, and took in the rows of any other file that matched. Such a file is read by its name alone now.
