### A `float32` constant beside other values is a FLOAT

0.12.2 refuses arithmetic and `round` on a column of `float32` constants. `round`, `ceil`, `floor`, `abs`, `-v`, `v ** v` and a cast
to `decimal` are now refused on every column that holds a `float32` constant or NULL beside other values, such as a `union`
that starts with one, as they are on a table's `float32` column. They were proved as double arithmetic, and the rows could differ from
Ibis's. Cast the column to `float64` first
([Upgrading](upgrading.md#computing-on-a-column-that-holds-a-float32-constant),
[#6122](https://github.com/AlexanderNenninger/sverify/issues/6122)).
