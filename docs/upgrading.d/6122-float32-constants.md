`round`, `ceil`, `floor`, `abs`, `-v`, `v ** v` and a cast to `decimal` stop with an
`UnsupportedError` on a column that holds a `float32` constant or NULL beside other values, as
they do on a table's `float32` column. Cast the column to `float64` first
([#6122](https://github.com/AlexanderNenninger/sverify/issues/6122)):

| Stops | Write |
|---|---|
| `u.v.round(2)` after `u = a.union(b)`, where `a.v` is a `float32` constant or NULL and `b.v` a `float32` column | `u.v.cast("float64").round(2)` |
| `u.v.round(2)` after `u = t.select(v=ibis.ifelse(t.k < 2, ibis.literal(0.1, "float32"), ibis.null("float32")))` | `u.v.cast("float64").round(2)` |
| `u.v.abs()`, `-u.v`, `u.v.ceil()`, `u.v.floor()` or `u.v ** u.v` on either column | the same with `u.v.cast("float64")` for `u.v` |
| `u.v.cast("decimal(9, 4)")` on either column | `u.v.cast("float64").cast("decimal(9, 4)")` |

A stored node with such a query stops at its next refresh, before it writes, and its table
stays as it was. With the cast in the query, the next refresh computes the node again from
the rows its sources return now. Over a `from_query` source that no longer gives a stored
row, it stops with `SinkKept` and writes nothing: write the node to a new sink then.
