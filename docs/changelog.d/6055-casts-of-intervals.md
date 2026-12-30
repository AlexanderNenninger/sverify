### A cast of an interval is refused

`CAST(z AS VARCHAR)` over a column `z` that holds an interval was proved and returned its microseconds,
`259200000000`, where DuckDB gives `3 days` ([#6055](https://github.com/AlexanderNenninger/sverify/issues/6055)).
Casts to a number or a timestamp, which DuckDB doesn't have, returned them too, also of an interval written in the cast.
Ibis's `z.cast(...)` and `z.as_unit(...)` did the same, and so did a cast of a list of intervals. sverify now refuses all of these. For the time between two
timestamps as a number, use `date_diff('second', a, b)`, or `b.delta(a, unit="second")` in Ibis.
