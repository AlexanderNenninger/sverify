A plan that decides on a sum, a mean or a statistic of doubles is refused in more places, since
the engine rounds such a value and may decide otherwise. A plan that ran before may now raise
`RouteError`:

- `HAVING` on a sum or mean of such values, as in `SUM(total) > 1000` with `total` a sum of
  doubles, however far the sum is from the threshold.
- `first`, `last`, `collect` and `group_concat` ordered by such a value, `COUNT(DISTINCT ...)`
  and `MODE` of one, and a remainder, `atan2`, `tan` or black box computed from one.
- A run or sink that must reproduce, for a plan verified under an engine's own semantics
  (`semantics="duckdb"`) that ranks, limits, groups, joins or filters by such a value. A sink
  asks for this by default.
- `run_sharded` with `floats="plan"` for a plan with a `HAVING` on one, unless you pass
  `tolerance=True` and read `rows_exact`.

A refresh of a node whose plan is refused raises `RouteError` and leaves the stored table as it
was; the table stops following its source until you change the node. The routes of a group are
checked before any node runs, so one refused node stops the refresh of the whole group.

Decide on an exact value instead: sum decimals or integers, for example
`_.amount.cast("decimal(18, 2)").sum()`, or store the aggregate in a node of its own and rank or
filter what it stored. To sum the stored values again, state a bound on them in the first
node's `ensures`.
