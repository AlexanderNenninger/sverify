### A run's check of a window `SUM` counts under `semantics="polars"`

A run checks that no frame's sum leaves its type. Under `semantics="polars"`, which wraps where DuckDB and Spark raise, that check now proves the plan: a `SUM` over a whole partition, over a `RANGE` frame, or over a `ROWS` frame whose sort keys leave no ties ([#6960](https://github.com/AlexanderNenninger/sverify/issues/6960)). Such a plan was unproved unless `requires` bounded the sum.

A `ROWS` frame over ties, such as a running total ordered by a column that repeats, stays unproved there: another order of the ties gives other sums. Add a column that breaks the ties to the `ORDER BY`, or write a `RANGE` frame.

`Report.to_json` has a new key, `assumed_check`, where a run checks such a sum: `covered` says whether a theorem covers the check, and `tested_because` why not.

`sverify-dbt` on Snowflake reports more tests as proved by the same rule: those that depend on such a sum, as `not_null` under `where total > 0` does. dbt still runs them, since nothing there checks the sum.
