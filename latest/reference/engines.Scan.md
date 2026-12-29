## engines.Scan


The rows of a table at one version, as files to read.


Usage

``` python
engines.Scan(
    files,
    schema,
    deleted=None,
    where=None,
    origin="",
    field_ids=None,
    equality=(),
    physical=None,
    partitions=None,
    storage=None,
    _lost=False
)
```


Whoever builds a scan meets its precondition: each file stores each column of [schema](Node.schema.md#sverify.Node.schema) at the column's type or at a type `widens` to it. An engine's read is claimed only for files that meet it. Delta's and Iceberg's sources meet it from the format's protocol, which sverify trusts (docs/trusted-base.md); Spark reads the files at [schema](Node.schema.md#sverify.Node.schema)'s types without comparing each file's own.


## Attributes


`files: tuple[str, …]`  
The Parquet files, as local paths.

`schema: pa.Schema`  
The table's schema.

`deleted: pa.Table | None`  
The deleted rows: a table with a `file` (one of `files`) and a `pos` (int64, the row's position in the file) column, or None.

`where: str | None`  
A SQL condition on the columns: the rows are those on which it is TRUE. None: every row.

`origin: str`  
Where the rows come from, such as `orders@v3`.

`field_ids: tuple[int, …] | None`  
The Parquet field id of each column of [schema](Node.schema.md#sverify.Node.schema), in order (Iceberg, Delta's column mapping by id): the files are read by id, so a column renamed since a file was written is still found. None: by name.

`physical: tuple[str, …] | None`  
The name each column of [schema](Node.schema.md#sverify.Node.schema) has in the files (Delta's column mapping by name), in order. None: the column's own name.

`partitions: pa.Table | None`  
The partition columns' values: a table whose first column is the file (one of `files`), under any other name, and with a column, named and typed as in [schema](Node.schema.md#sverify.Node.schema), for each partition column, one row per file. Those columns are not read from the files. None: no partition columns.

`equality: tuple[EqualityDelete, …]`  
Iceberg equality deletes, applied to their data files.

`storage: Storage | None`  
How to open the files when they are URIs of an object store (`s3://...`): its options and credentials, by name. Resolved where the scan is attached, never kept in the descriptor. None: local files.
