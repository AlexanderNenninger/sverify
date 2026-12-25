### A check of assumed preconditions over rows that DuckDB's rounding chose is refused

A plan with an assumed precondition, such as a `SUM` that fits 64 bits, runs as two statements: the check and the plan. Under `semantics="duckdb"`, a filter, key, sort or join on a sum, mean or statistic of doubles may keep other rows in each, since DuckDB adds doubles up in an order of its own. The check could then pass on rows the run doesn't take ([#5272](https://github.com/AlexanderNenninger/sverify/issues/5272)).

- Such a run is now refused with a `PreconditionError` that names the precondition and what chose its rows, for example `SUM(n)` over the group with the smallest `SUM(x)`. A precondition checked below that choice runs as before.
- State a bound in `requires` that rules the overflow out, such as bounds on `n` with a row cap, or run with `on_inferred="warn"`.
