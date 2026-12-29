## threshold()


A check that lets some rows fail (Great Expectations' `mostly`, Soda's


Usage

``` python
threshold(
    cond,
    *,
    passes=(),
    fails=(),
    none_failing=0,
    empty=0,
)
```


`invalid_count < 10` or `*_percent`, dbt's `error_if` and `warn_if`), stated by its strict condition `cond`.

When `cond` holds on every row, no row fails, so the check passes if the tool's measure at that point meets its threshold: `none_failing` on a table with rows, `empty` on an empty one, where the tool's own SQL decides. [threshold](threshold.md#sverify.threshold) checks both, and the result in `ensures` is proved when `cond` is. It is no precondition: [requires](ContractedTransform.md#sverify.ContractedTransform.requires) refuses it.


## Parameters


`cond: Any`  
The strict condition, in any form `ensures` takes.

`passes: Sequence[str] = ()`  
The comparisons the measure meets when the check passes, as the tool writes its threshold: `"< 10"`, `">= 0.95"`, `"between 0 and 5"`, `"not between 0 and 5"`.

`fails: Sequence[str] = ()`  
The comparisons the measure meets when the check fails, as dbt's `error_if` and `warn_if`: `"!= 0"`, `"> 10"`.

`none_failing: float | None = ``0`  
The measure when no row fails, on a table with rows: 0 for a count or share of failing rows, 1 for a share of passing rows, None when the tool's SQL gives NULL (`SUM` of no rows).

`empty: float | None = ``0`  
The measure on an empty table, or None when the tool's SQL gives NULL or an error there (a share that divides by the row count).


## Returns


`Threshold`  
A [Threshold](types.Threshold.md#sverify.types.Threshold), for `ensures`.


## Raises


`ValueError`  
The check fails even when no row breaks `cond` (on a table with rows or on an empty one), it has no comparison, or a comparison cannot be read.


## Examples

Soda's `invalid_count < 10` for valid values S, M and L:

``` python
sv.threshold("size IN ('S', 'M', 'L') OR size IS NULL", passes=["< 10"])
```
