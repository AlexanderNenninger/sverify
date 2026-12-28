### Iceberg tables in folders with `%20` or `[` in their names

Two cases read or judged the wrong files, both on a local disk ([#6413](https://github.com/AlexanderNenninger/sverify/issues/6413)):

- An `IcebergSource` or `IcebergSink` in a folder whose name holds an encoded character, such as `a%20b`, used the folder `a b`. Usually that failed, as the folder didn't exist. If it held a copy of the table, sverify read the copy's rows.
- The check on DuckDB that an Iceberg file has field ids read a file name with `[`, `*` or `?` as a pattern. It could judge another file, and so refuse a good table or read NULL from a file without ids.
