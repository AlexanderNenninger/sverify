### Spark reads a file or folder named with `*`, `?` or `{` as itself

A Delta or Iceberg table in a folder whose name holds `*`, `?`, `[` or `{` was read by Spark as a pattern, so a copy of the table in a folder that the pattern matches added its rows, with no report ([#6338](https://github.com/AlexanderNenninger/sverify/issues/6338)). Spark's native scan names each data file and each equality-delete file as itself now, as its state store did. DuckDB and Polars are fixed in #6330.
