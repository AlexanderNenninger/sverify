A query that computes on a `float32` column which comes from a constant stops with an
`UnsupportedError`, as one on a table's `float32` column does. Cast the column to `float64`
where it's used ([#6122](https://github.com/AlexanderNenninger/sverify/issues/6122)):

| Stops | Write |
|---|---|
| `u.v.round(2)` after `u = t.select(v=ibis.literal(0.1, "float32"))` | `u.v.cast("float64").round(2)` |
| `u.v * u.v` after `u = a.union(b)`, where either input's `v` is a `float32` | `w * w` after `u.mutate(w=u.v.cast("float64"))` |
| `u.v.round(2)` after `u = t.group_by(v=c)` or `t.aggregate(v=c.max())`, where `c` is an `ifelse` of `float32` constants | `u.v.cast("float64").round(2)` |

A stored node with such a query stops at its next refresh, before it writes, and its table
stays as it was. Only Polars could store one. With the cast in the query, the next refresh
computes the node again from the rows its sources return now. Over a `from_query` source
that no longer gives a stored row, it stops with `SinkKept` and writes nothing: write the
node to a new sink then.
