### A float32 constant beside other values is a FLOAT

`round` was proved as double arithmetic on a column that holds a `float32` constant or NULL
and other values: a `union` that starts with one, or a `case` that returns a constant or
NULL. The rows could then differ from Ibis's. `round`, `ceil`, `floor`, `abs`, `-v`, `v ** v`
and a cast to `decimal` are refused on such a column now, as they are on a table's `float32`
column. Other arithmetic and statistics on it were refused before. Cast the column to
`float64` first.
