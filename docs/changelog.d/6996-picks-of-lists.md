### DuckDB: `first` and `last` of a list, a struct or an ordered `FLOAT` under `sv.equivalent()`

DuckDB gives `[0.0]` for `first(l)` where the row holds `[-0.0]`, and drops the sign of a NaN. sverify ran such a query under `sv.equivalent()`, which tells `-0.0` from `0.0`, and the result was wrong. The run is now refused, and the message names the ways out, such as `sv.equivalent(zeros="canon")` ([#6996](https://github.com/AlexanderNenninger/sverify/issues/6996)).

A query that goes on to compute with such a value, or has a join, a window, an aggregate or a `LIMIT` above it, is refused on DuckDB under every postcondition. Pick the value the query reads instead: `first(l[1])` for `first(l)[1]`. For a `FLOAT`, pick it as a `DOUBLE`, which keeps the row's own value: `first(f::DOUBLE ORDER BY i)`. Polars and Spark give the row's own value and run as before.
