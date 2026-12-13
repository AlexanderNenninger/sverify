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
| [violations()](#violations) | How many rows break it: one query over the ranges ordered by start, |

------------------------------------------------------------------------


#### check_types()


Refuse a range whose columns `<` does not order as numbers: doubles


Usage

``` python
check_types(t, schema)
```


(NaN, two zeros) and strings (collation) have no rule in v1.


------------------------------------------------------------------------


#### violations()


How many rows break it: one query over the ranges ordered by start,


Usage

``` python
violations(table)
```


NULLs last, in each group (`by`, NULLs equal). A row is flagged when its start is NULL, its end is before its start, or it has a next row and its end is NULL or after that row's start. Zero flagged rows is exactly the condition: sorted so, each end is at or before the next start, and each start is at or before its end.
