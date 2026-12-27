### A route lists every check a run may stop on at a limit of its engine

Some runs of a proved plan stopped with an error that nothing in the report had announced, although
the data met every stated condition. A route now lists those checks, each with what it needs of the
data (`Route.kept_checks`, and the route's line):

- a `SUM` or `AVG` of doubles, grouped or over a window, of which a partial sum passes the largest
  double. A range for the column together with a row cap (`sv.max_rows`) removes the check from the
  list;
- a `VARIANCE` or `STDDEV` whose sum of squared deviations passes the largest double, or a `COVAR`
  of which a partial sum of the products of the deviations does, though the result would fit. The
  report's own sentence on it says so too;
- a `CORR` whose spreads are too small or too large for the engine's arithmetic. The report's own
  sentence on it says so too ([#5221](https://github.com/AlexanderNenninger/sverify/issues/5221));
- a division on Polars by a column that may be subnormal (below about 2.2e-308, and not zero);
- `QUANTILE_CONT` of more than 10^14 values on DuckDB;
- a `SUM` or `AVG` of wide decimals whose partial sums leave the engine's 128 bits;
- an operation on a value the engine rounds, on Polars and Spark as on DuckDB, also where the check
  is written only because a row cap wasn't read
  ([#5425](https://github.com/AlexanderNenninger/sverify/issues/5425)).

Verdicts don't change: `proved` speaks of the portable semantics, which has a value there. The
errors now name the condition as well, after the same kind as before: "overflow to infinity: the run
needs that every partial sum of a group stays within the largest double". On Polars an aggregate's
error starts with its kind now, as on the other engines, and no longer with the function's name
([#6141](https://github.com/AlexanderNenninger/sverify/issues/6141)).
