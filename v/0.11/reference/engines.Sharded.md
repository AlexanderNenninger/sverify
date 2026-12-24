## engines.Sharded


`run_sharded(..., tolerance=True)`: the result, and how far its split


Usage

``` python
engines.Sharded(
    table,
    tolerance=dict(),
    rows_exact=True,
)
```


doubles may be from Lean's values.


## Parameter Attributes


`table: pa.Table`  
The plan's result, as [run_sharded](engines.run_sharded.md#sverify.engines.run_sharded) returns it.

`tolerance: dict[str, list[float]] = dict()`  
Per output column that holds a split double `SUM` or `AVG` (or an expression of one), per row: the bound τ on `|value − Lean's value|`. `math.inf` where no bound holds: the column is computed from a split double by an expression, or its group misses the bound's conditions (NaN, an infinity, near overflow, more than 2³² values). Other columns are Lean's values.

`rows_exact: bool = ``True`  
False when a filter above the aggregate (`HAVING`) reads a split double: a group near its threshold may be kept here and dropped by Lean, or the reverse. The kept rows are still within [tolerance](engines.Sharded.md#sverify.engines.Sharded.tolerance).
