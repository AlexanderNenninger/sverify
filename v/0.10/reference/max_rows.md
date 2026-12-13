## max_rows()


A cap on an input's row count: at most `n` rows.


Usage

``` python
max_rows(n)
```


In [requires](ContractedTransform.md#sverify.ContractedTransform.requires) it is checked on the data (`COUNT(*) <= n`) like [unique](unique.md#sverify.unique), or proved from the record counts of a Delta or Iceberg table's files; an incremental view checks it on every batch. Lean carries the caps through the plan (`Rel.maxRows`, and a join on a [unique](unique.md#sverify.unique) key of its right side keeps the left side's rows, `Rel.capJoins`), and `Report.rows` bounds the output. In `ensures` it is proved from them.

With a cap, an integer `SUM` of values in `[-m, m]` over at most `n` rows, with `n · m < 2⁶³`, is proved to fit 64 bits, and needs no check on the data, and a `COUNT` is at most `n`, so `x * COUNT(y)` with `x` in `[-m, m]` fits as well. Error bounds of floating-point aggregates grow with the number of rows, so `SUM` and `AVG` of doubles get their bounds only from inputs with a cap: a sum of at most `n` values in `[lo, hi]` lies within the proved tolerance of `[min(lo, n·lo), max(hi, n·hi)]`, and their mean within it of `[lo, hi]` (`docs/float-bounds.md`). Caps of up to `2³²` rows give bounds.


## Parameters


`n: int`  
The largest number of rows the input may have.


## Returns


`MaxRows`  
A [MaxRows](types.MaxRows.md#sverify.types.MaxRows) condition, for [requires](ContractedTransform.md#sverify.ContractedTransform.requires) or `ensures`.


## Raises


`ValueError`  
`n` is negative.
