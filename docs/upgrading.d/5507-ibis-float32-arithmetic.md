Ibis expressions that compute on a float32 column stop with an `UnsupportedError`, which
shows the same expression with the cast to write
([#5507](https://github.com/AlexanderNenninger/sverify/issues/5507)):

| Stops | Write |
|---|---|
| `t.f / 2`, also `//` and `%` | `t.f.cast("float64") / 2` |
| `t.f + 0.1`, also `-` and `*` with such a constant | `t.f.cast("float64") + 0.1` |
| `t.f.fill_null(0.0).sum()`, also `mean`, `var`, `std`, `median` | `t.f.cast("float64").fill_null(0.0).sum()` |
| `t.f.clip(lower=ibis.literal(1e-05, "float32"))`, a bound with an exponent | `t.f.cast("float64").clip(lower=1e-05)` |
| `t.f > t.n * 0.1`, or beside a column that holds a constant | `t.f.cast("float64") > t.n * 0.1` |

`t.f.sum()` alone, and the other statistics of a float32 column, were refused before and
still are. The same cast helps.

`t.f.fill_null(0.1)` still runs, and so do `coalesce`, `ifelse`, `cases`, `greatest` and
`least` with a constant. The constant is rounded to single precision now, so 0.1 comes out
as 0.10000000149011612. To keep it exact, cast the column first:
`t.f.cast("float64").fill_null(0.1)`.

A stored node resumes once the cast is written, since its plan is then the one 0.12 wrote
without it. Without the cast, a node with a filled constant counts as changed: its next
refresh computes it again, or stops if it keeps final time buckets.
