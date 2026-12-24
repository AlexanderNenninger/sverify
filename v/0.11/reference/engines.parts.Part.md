## engines.parts.Part


A directory of Parquet files, deleted with its last holder.


Usage

``` python
engines.parts.Part(
    path,
    schema,
    backend,
)
```


## Attributes


`path`  
The directory.

`rows`  
How many rows it holds.

`low`  
The least weight in it, None if it has no weight column.

`high`  
The greatest weight in it, None if it has none.
