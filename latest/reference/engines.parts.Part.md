## engines.parts.Part


A directory of Parquet files, deleted with its last holder in the


Usage

``` python
engines.parts.Part(
    path,
    schema,
    backend,
    *,
    written=None,
)
```


process that made this object.


## Attributes


`path`  
The directory.

`rows`  
How many rows it holds.

`low`  
The least weight in it, None if it has no weight column.

`high`  
The greatest weight in it, None if it has none.

`checked`  
A part with a negative weight that was checked against every part before it: added to them, no weight is negative (a delete, ruling 459). It answers [has_negative](engines.Store.md#sverify.engines.Store.has_negative) only.


## Parameters


`written: int | None = None`  
How many rows the engine says it wrote there, None where it doesn't say.


## Raises


`OSError`  
The files hold another number of rows, such as where one of them is damaged and the engine leaves it out (#5855).
