### A stated tolerance on doubles is checked under `semantics="duckdb"` too

Under an engine's own semantics, `sv.equivalent(floats="exact")` or a tolerance
was reported as proved without a check. A `SUM` of doubles, which DuckDB rounds
in the order it adds them, was `PROVED` within `1e-6` although a run could
return `0.0` for an exact sum of `1.0`. The report is now proved only where the
engine's own bound on each double column is within what you state.

Reports that state `floats="exact"` or a tolerance can go from proved to
unproved, and their runs are then refused:

- under `semantics="duckdb"`, or another engine's own: a sum, a mean or a
  variance of doubles whose bound is larger than what you state, or that has
  none, such as twice a `SUM`;
- under the portable semantics as well: such a sum used as a group key
  (`GROUP BY s`) or held in a list.

The report names the column, and its bound and a tolerance that holds where
there is one. Where there is none, state `floats="plan"`, which claims nothing
about that column. A list of the source's own doubles and a key such as
`max(x)` are exact and stay proved. A stated tolerance says nothing of which
rows a sum keeps, in a filter or a `LIMIT`
([#6654](https://github.com/AlexanderNenninger/sverify/issues/6654),
[#6668](https://github.com/AlexanderNenninger/sverify/issues/6668)).
