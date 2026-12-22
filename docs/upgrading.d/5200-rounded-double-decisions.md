A plan that decides on a sum, a mean or a statistic of doubles is refused in more places, since
the engine rounds such a value and may decide otherwise. A plan that ran before may now raise
`RouteError`:

- `first`, `last`, `collect` and `group_concat` ordered by such a value, `COUNT(DISTINCT ...)`
  and `MODE` of one, and a remainder, `atan2`, `tan` or black box computed from one.
- A run or sink that must reproduce, for a plan verified under an engine's own semantics
  (`semantics="duckdb"`) that ranks, limits, groups, joins or filters by such a value. A sink
  asks for this by default.
- `run_sharded` with `floats="plan"` for a plan with a `HAVING` on one, unless you pass
  `tolerance=True` and read `rows_exact`.

Decide on an exact value instead: sum decimals or integers, for example
`_.amount.cast("decimal(18, 2)").sum()`, or store the aggregate in a node of its own and rank or
filter what it stored.
