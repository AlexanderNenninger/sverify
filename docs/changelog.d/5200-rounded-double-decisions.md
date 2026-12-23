### Decisions on a rounded double are refused in more places

An engine adds doubles in an order of its own, so a `SUM`, an `AVG` or a statistic of doubles
is rounded differently from run to run. Sverify refuses a plan that decides rows on such a
value, and missed these cases:

- An aggregate's own `ORDER BY` and `DISTINCT`: `first(x ORDER BY total)`, `collect` or
  `group_concat` in that order, and `COUNT(DISTINCT total)`, with `total` a sum of doubles.
  DuckDB, Polars and Spark could return a wrong value for a plan reported as proved. These
  plans are now refused: order by, or count, an exact column, such as a sum of decimals or
  integers ([#5200](https://github.com/AlexanderNenninger/sverify/issues/5200)).
- `HAVING SUM(total)` or `AVG(total)`, where `total` is itself a sum of doubles: the check a run
  makes on the data covered the outer sum alone
  ([#5214](https://github.com/AlexanderNenninger/sverify/issues/5214)).
- `MODE(total)`, and a function that jumps: a remainder as in `total % 1.0`, `atan2`, `tan` and
  a black box.
- `reproducible=` with a plan verified under the engine's own semantics
  (`semantics="duckdb"`): a rank, a `LIMIT` or a `GROUP BY` on a sum of doubles was accepted,
  and two runs could give different rows. A sink's default asks for the same and accepted it
  too. The run is now refused. Without `reproducible=` it runs as before
  ([#5201](https://github.com/AlexanderNenninger/sverify/issues/5201)).
- `run(unverified=True, reproducible=...)`: such a plan, or one with a `HAVING` on a sum of
  doubles, is now refused.
- `run_sharded(reproducible=sv.equivalent(floats="plan"))`: a plan with a `HAVING` on a split
  double needs `tolerance=True`, whose result says whether the kept rows are exact
  (`Sharded.rows_exact`).
