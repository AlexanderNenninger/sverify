## rows_per()


A bound on the rows per key: at most `at_most` rows agree on `cols`,


Usage

``` python
rows_per(
    *cols,
    at_most=None,
)
```


`rows_per("customer", "day", at_most=3)`.

In [requires](ContractedTransform.md#sverify.ContractedTransform.requires) it is checked on the data like [unique](unique.md#sverify.unique) (a `GROUP BY` of `cols`, with NULLs in one group), or proved from a row-count fact of a Delta or Iceberg table with at most `at_most` rows. `unique(*cols)` is `rows_per(*cols, at_most=1)`.

Lean carries the bounds through the plan (`Rel.perKey`): filters, sorts, `DISTINCT`, semi-joins, projections and unions keep them, and so does a join on a [unique](unique.md#sverify.unique) key of its right side, which gives each left row at most one partner. An aggregate grouping by all of `cols` then has groups of at most `at_most` rows (`Rel.groupRows_sound`). So an integer or decimal `SUM` of values in `[-m, m]` per group is proved to fit its type when `at_most · m` does, where a cap on the whole table ([max_rows](max_rows.md#sverify.max_rows)) would have to bound every group at once. The report keeps the bounds per relation internally (`RelationRows`).

In [requires](ContractedTransform.md#sverify.ContractedTransform.requires), incremental views do not check it on batches yet, and refuse it. In `ensures` with `on_unproved="check"` they check it on each batch together with the stored rows of its keys.


## Parameters


`cols: str = ()`  
The names of the key's columns.

`at_most: int | None = None`  
The most rows that may agree on them.


## Returns


`RowsPer`  
A [RowsPer](types.RowsPer.md#sverify.types.RowsPer) condition, for [requires](ContractedTransform.md#sverify.ContractedTransform.requires).


## Raises


`ValueError`  
A column is not a name, or `at_most` is missing or negative.
