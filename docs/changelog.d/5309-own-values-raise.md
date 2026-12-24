### `semantics="duckdb"` lists what DuckDB's rounding may raise

Under `semantics="duckdb"`, a plan could be `proved` with no errors and still stop on DuckDB with a domain error or a division by zero. DuckDB rounds a sum, mean or statistic of doubles in its own way, so `sqrt(0.1 - AVG(x))`, with every `x` at most `0.1`, may get an argument just below zero ([#5309](https://github.com/AlexanderNenninger/sverify/issues/5309)). No wrong rows came of it, since the run stops.

- Such a plan is now `unproved`, with an error of kind `own_raise` that names the call and where it is. It covers `sqrt`, `ln`, the other logarithms, `asin`, `acos`, `pow` and a divisor, in computed columns, conditions, grouping keys and aggregates' arguments.
- Clamp the argument to get the proof back, as in `sqrt(greatest(0.1 - AVG(x), 0))` or `1.0 / greatest(d, 1e-300)`, ask first in a `CASE` or with `NULLIF`, or state bounds in `requires` that keep it clear of the edge.
- `Route.evidence` of a native run is `"tested"` where such a function reads a rounded double and no theorem says that its argument stays inside.

Casts of a rounded double at the edge of the target type aren't covered yet.
