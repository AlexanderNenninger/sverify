### `not_null` on a list or `BLOB` column is proved

`x IS NOT NULL` on a list column or an opaque one, such as a DuckDB `BLOB`, no longer counts as
depending on the order of a list's elements, so a verdict that rested on it alone is `proved`
instead of `unproved` ([#6349](https://github.com/AlexanderNenninger/sverify/issues/6349)). A
condition that also reads the column another way still depends on the order.
