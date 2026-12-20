### A window over ties that chooses rows is an open choice for the assumed check

A filter, a join's condition, a group key or a `DISTINCT` that reads a window
over ties, as `WHERE ROW_NUMBER() OVER (...) = 1` does, decides which rows reach
the operators above it, as a `LIMIT` does. On an engine whose rows are open
(Spark), the run-time check of an assumed overflow above such a window is now
refused before the run, as it is above a `LIMIT`: declare an order key unique,
order by a key that makes the order total, run on another engine, or verify with
`on_inferred="warn"`. On an engine that numbers the rows (DuckDB, Polars), the
run keeps the numbering where the check holds a `LIMIT`, a pick or such a window,
so the check and the run take the same rows. The refusal and the warning no
longer suggest `reproducible=`, which refuses such a plan before it runs
([#4629](https://github.com/AlexanderNenninger/sverify/issues/4629)).

An as-of join's match is such a window. On Spark, an as-of join below a value
the report assumes is now refused, with or without a tolerance, unless both
sides declare `(by, on)` unique. Declare `sv.unique(*by, on)` on both sides, or
run on DuckDB or Polars.
