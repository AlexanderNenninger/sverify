## types.NonOverlapping


The ranges `[lo, hi)` do not overlap per combination of `by` (see


Usage

``` python
types.NonOverlapping(
    lo,
    hi,
    by=(),
)
```


[non_overlapping](non_overlapping.md#sverify.non_overlapping)).


## Attributes


`lo: str`  
The column the range starts at.

`hi: str`  
The column the range ends before.

`by: tuple[str, …]`  
The columns the ranges are kept apart by.


## Methods

| Name | Description |
|----|----|
| [check_types()](#check_types) | Refuse a range whose columns `<` does not order as numbers: doubles |

------------------------------------------------------------------------


#### check_types()


Refuse a range whose columns `<` does not order as numbers: doubles


Usage

``` python
check_types(t, schema)
```


(NaN, two zeros) and strings (collation) have no rule in v1.
