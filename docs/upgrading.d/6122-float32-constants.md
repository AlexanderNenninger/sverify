A query that computes on a `float32` column which comes from a constant stops with an
`UnsupportedError`, as one on a table's `float32` column does. Cast the column to `float64`
where it's used ([#6122](https://github.com/AlexanderNenninger/sverify/issues/6122)):

| Stops | Write |
|---|---|
| `u.v.round(2)` after `u = t.select(v=ibis.literal(0.1, "float32"))` | `u.v.cast("float64").round(2)` |
| `u.v * u.v` after `u = a.union(b)`, where either input's `v` is a `float32` | `w * w` after `u.mutate(w=u.v.cast("float64"))` |

If you kept a result of such a query, run it again after the change.
