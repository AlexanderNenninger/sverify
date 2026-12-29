## engines.parts.Part


A directory of Parquet files, deleted with its last holder in the


Usage

``` python
engines.parts.Part(
    path,
    schema,
    backend,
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
A part with a negative weight that was checked against every part before it: added to them, no weight is negative (a delete, ruling 459). It answers [has_negative](profiles.Runtime.md#sverify.profiles.Runtime.has_negative) only.
