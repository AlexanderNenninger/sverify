### A stated tolerance on doubles is checked under `semantics="duckdb"` too

Under an engine's own semantics, `sv.equivalent(floats="exact")` or a tolerance
was reported as proved without a check. A `SUM` of doubles, which DuckDB rounds
in the order it adds them, was `PROVED` within `1e-6` although a run could
return `0.0` for an exact sum of `1.0`. The report is now proved only where
that engine's own bound on each double column is within what you state, as under
the portable semantics. An unproved report names the column, its bound and a
tolerance that holds. Some plans have no such bound, such as twice a `SUM` of
doubles, and then no tolerance is met: state `floats="plan"`, which claims
nothing about that column. The same holds of a list that holds sums, and of a
sum that is a group key (`GROUP BY s`). Both were also proved under the
portable semantics, so a portable report on such a query can go from proved to
unproved. A list of the source's own doubles is exact and stays proved. A stated tolerance
says nothing of which rows a sum keeps, in a filter or a `LIMIT`
([#6654](https://github.com/AlexanderNenninger/sverify/issues/6654)).
