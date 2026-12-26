### A float32 constant is a FLOAT

Arithmetic, `round` and statistics on a column that starts with a `float32` constant or
NULL were proved as double arithmetic: the constant as a column, as the first input of a
`union`, as a grouping key, or through `greatest`, a `case` or an aggregate such as `max`.
The rows then differed from Ibis's.
These queries are refused now, as they are on a `float32` column. Cast the column to
`float64` first.
