### A float32 constant beside other values is a FLOAT

`round` was proved as double arithmetic on a column that holds a `float32` constant or NULL
and other values: a `union` that starts with one, or a `case` that returns a constant or
NULL. The rows could then differ from Ibis's. `round`, arithmetic and statistics on such a
column are refused now, as they are on a table's `float32` column. Cast the column to
`float64` first.
