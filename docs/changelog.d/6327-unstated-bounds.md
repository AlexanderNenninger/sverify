### An engine proves an error bound only from what it states

An engine package whose manifest left out how the engine sums doubles (`sum_order`), sums a window
(`window_sum_algo`) or computes a variance (`stat_algo`) still got error bounds marked proved. Such
a bound is no longer proved. The bound of `EXP` was marked proved for any engine too. An engine that
isn't the reference's `libm` now states `exp` in `elemUlps`, and its bound is proved up to 2 ulps
([#6327](https://github.com/AlexanderNenninger/sverify/issues/6327)). DuckDB, Polars and Spark
report the same bounds.

An engine that sverify has no profile of had the bounds of the profiled engines, marked proved. It now has
none, and the report says why.
