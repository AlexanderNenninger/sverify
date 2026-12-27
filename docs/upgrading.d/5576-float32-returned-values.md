A query that computes on a `float32` value returned by `greatest`, `least`, `any_value`
(Ibis's `arbitrary`), `first`, `last`, `mode`, `arg_min`, `arg_max` or `quantile_disc`
stops with an `UnsupportedError`. Cast the value to `float64`
([#5576](https://github.com/AlexanderNenninger/sverify/issues/5576)):

| Stops | Write |
|---|---|
| `ibis.greatest(t.f, t.g) * 2.5` | `ibis.greatest(t.f, t.g).cast("float64") * 2.5` |
| `t.f.arbitrary()`, then `sum`, `mean` or `round` of it | `t.f.arbitrary().cast("float64")` |
| `t.l[0].round(2)` of an `array<float32>` | `t.l[0].cast("float64").round(2)` |
| `any_value(f)::DECIMAL(9, 2)` in SQL | `any_value(f)::DOUBLE::DECIMAL(9, 2)` |

`min` and `max` of a `float32` column were refused here before. Returning, comparing and
grouping by such a value still works without the cast, and so does every `float64` column.
In a query over a table with a `float32` column, or that names a `float32` elsewhere, some
`float64` values stop too, since sverify doesn't know their type yet
([#5859](https://github.com/AlexanderNenninger/sverify/issues/5859)): an element of a nested
list, of a list that `filter`, `map`, `concat` or `flatten` returns, or of a list built with a
constant, and a field of a struct. A cast to `float64` doesn't help there, since Ibis drops it.
Write the value to a sink of its own as a column, and compute on it in the next node: a node
without a sink stores nothing, and the next one is refused too. An element of a
`float64` list column works as before.
