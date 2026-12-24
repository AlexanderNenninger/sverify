## types.RowsPer


At most `n` rows per combination of `cols` (see [rows_per](rows_per.md#sverify.rows_per)).


Usage

``` python
types.RowsPer(
    cols,
    n,
)
```


## Attributes


`cols: tuple[str, …]`  
The key's column names, in the order given to [rows_per](rows_per.md#sverify.rows_per).

`n: int`  
The bound.
