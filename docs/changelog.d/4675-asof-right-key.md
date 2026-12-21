### An as-of join with a key on its right side is deterministic

`sv.asof_join` with `(by, on)` declared unique on the right side alone now
gives a deterministic report: each left row matches one right row, whatever
order the left rows take
([#4675](https://github.com/AlexanderNenninger/sverify/issues/4675)). A key on
the left side is no longer needed. On Spark, such a join below a value the
report assumes, such as a `SUM` it can't bound, now runs, and its verdict
under `semantics="spark"` is proved with checks. The refusal without the
right key names that key as its way out.
