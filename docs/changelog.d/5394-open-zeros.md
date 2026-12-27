### No engine runs a plan whose zero it leaves open under `zeros="exact"`

A postcondition that tells `-0.0` from `0.0`, such as `sv.equivalent()` without arguments,
now refuses an engine that leaves the sign open. Before, `x + 0.0` was proved and ran on
Polars, which returned `-0.0` where the portable semantics gives `0.0`. The same holds for a
`MIN`, a `MAX` and a `DISTINCT` or `GROUP BY` key of doubles on every engine. The reason names
the place and the way out: `zeros="canon"`, or a `CASE` in an outer query that fixes the zero.
That `CASE` now works for an addition or subtraction too
([#5394](https://github.com/AlexanderNenninger/sverify/issues/5394)).
