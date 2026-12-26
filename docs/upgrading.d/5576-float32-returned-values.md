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
An element of a `float64` list, or a field of a struct, stops too where the query also reads
a `float32`, since sverify doesn't know its type yet. The same cast helps.
