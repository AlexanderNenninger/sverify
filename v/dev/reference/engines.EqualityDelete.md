## engines.EqualityDelete


An Iceberg equality delete file: the rows of `applies_to` (data files,


Usage

``` python
engines.EqualityDelete(
    file,
    ids,
    columns,
    applies_to,
)
```


as local paths) that match one of its rows on [columns](types.Counterexample.md#sverify.types.Counterexample.columns) are deleted, NULL matching NULL. The Iceberg table spec ("Equality Delete Files", "Scan Planning") applies an equality delete to a data file of a strictly lower data sequence number in the same partition, and says "null values in an equality-delete column match null values"; `applies_to` lists the data files of a lower sequence number than the delete file.


## Attributes


`file: str`  
The delete file, a local path.

`ids: tuple[int, …]`  
The Iceberg field ids the file's rows are compared on.

`columns: tuple[str, …]`  
The table's column of each id, by name in `Scan.schema`.

`applies_to: tuple[str, …]`  
The data files it applies to.
