## asof_join()


Match each left row with the latest right row at or before it.


Usage

``` python
asof_join(
    left, right, on, by=(), tolerance=None, *, how="left", max_pairs=MAX_PAIRS
)
```


`on` is the time column of both tables; rows match only when their `by` columns are equal and `left.on - tolerance <= right.on <= left.on`. The output has one row per left row, whatever its `by` and `on` values (an inner join drops the rows without a match). With `how="left"`, left rows without a match are kept with NULLs. A key of `left` that [requires](ContractedTransform.md#sverify.ContractedTransform.requires) states is proved a key of the output. The output has the left columns, then the right ones except `by`, with clashing names suffixed `_right` (so `on_right` is the time of the match).


## Parameters


`left: ir.Table`  
The table whose rows are matched; one output row per left row.

`right: ir.Table`  
The table to take the latest earlier row from. For the result to be determined, [requires](ContractedTransform.md#sverify.ContractedTransform.requires) must give it a key on `(*by, on)`.

`on: str`  
The time column, of the same name in both tables.

`by: str | Sequence[str] = ()`  
Columns that must be equal for rows to match, as one name or a sequence. Default: none.

`tolerance: Any = None`  
How much earlier than the left row a match may be (an Ibis interval, or a number for numeric time columns). Default None: no limit. The join computes `on - tolerance`, which overflows at the type's smallest value; a contract infers the lower bound on the left `on` column that rules it out.

`how: Literal[``"left", `<span class="st">`"inner"``]`</span>` = ``"left"`  
`"left"` (the default) keeps left rows without a match, with NULLs; `"inner"` drops them.

`max_pairs: int | None = MAX_PAIRS`  
The most pairs of rows (each left row with every right row of its `by` group) the join may compare, counted on the engine before each run ([Report.run](Report.run.md#sverify.Report.run)), whatever the tables are; the join is a range join, so its cost is that count, quadratic in the rows (an engine's range join with a [tolerance](engines.Sharded.md#sverify.engines.Sharded.tolerance) may skip most of them: DuckDB's does). DuckDB's `ASOF JOIN`, which runs a join without a [tolerance](engines.Sharded.md#sverify.engines.Sharded.tolerance), takes no count. Above it, the run raises [UnsupportedError](errors.UnsupportedError.md#sverify.errors.UnsupportedError). `None`: no cap. Default `MAX_PAIRS`, 10⁸, which keeps DuckDB's join under about 7 seconds.


## Returns


`ir.Table`  
An Ibis table expression, built from a range join and `ROW_NUMBER`.
