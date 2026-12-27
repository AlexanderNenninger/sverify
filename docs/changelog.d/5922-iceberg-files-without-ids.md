### An Iceberg file without field ids is refused instead of read as NULLs

If a tool adds a Parquet file without field ids to an Iceberg table and sets no name mapping, nothing tells which column of the file is which. DuckDB and Polars read every column of such a file as NULL, and a node could store those NULLs. The refresh now raises an error that names the file. To read it, set the table property `schema.name-mapping.default`, as pyiceberg's `add_files` does, or rewrite the file. Delta tables with column mapping by id are checked the same way ([#5922](https://github.com/AlexanderNenninger/sverify/issues/5922)).

DuckDB now reads the footers of a table's files once more for this, about 20 ms for 1,000 local files.
