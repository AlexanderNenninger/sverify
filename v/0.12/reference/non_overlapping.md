## non_overlapping()


The validity ranges `[lo, hi)` of a table do not overlap per combination


Usage

``` python
non_overlapping(
    lo,
    hi,
    *,
    by=(),
)
```


of `by`, as in a type-2 dimension: `non_overlapping("valid_from", "valid_to", by="customer_id")`. This is what `dbt_utils.mutually_exclusive_ranges` tests.

Every row has a `lo`; `hi` is NULL (an open end, at most one per `by`) or at least `lo`; and two rows with the same `by` values (NULLs equal) have ranges that end where or before the other begins. In [requires](ContractedTransform.md#sverify.ContractedTransform.requires) it is checked on the data (one query over the ranges ordered by start; the count is the rows that break it). Lean uses it where a join on `by` and `lo <= x < hi` (or `hi IS NULL OR x < hi`) gives each left row at most one partner: the left side's keys stay keys of the join (`Rel.keys`, `rangedKeys`), so `unique(order_id)` of a point-in-time join proves from `unique(order_id)` of the facts. The columns are integers, dates, timestamps, times or decimals; ends written `x <= hi` get no rule.


## Parameters


`lo: str`  
The name of the column the range starts at.

`hi: str`  
The name of the column the range ends before (NULL: no end).

`by: str | Sequence[str] = ()`  
The name or names of the columns the ranges are kept apart by.


## Returns


`NonOverlapping`  
A [NonOverlapping](types.NonOverlapping.md#sverify.types.NonOverlapping) condition, for [requires](ContractedTransform.md#sverify.ContractedTransform.requires).


## Raises


`ValueError`  
A column is not a name.
