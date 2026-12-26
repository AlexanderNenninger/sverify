### An engine's negative error bound is refused

The checker refuses an engine whose tables or manifest give an elementary function a negative
bound in `elemUlps`: the error bounds of its plans came out too small, down to below zero
([#5993](https://github.com/AlexanderNenninger/sverify/issues/5993)). An engine that isn't the
reference's `libm` must bound every elementary function of one argument, and the message now names
those it leaves out. It may leave out `log(b, x)`, `pow` and `atan2`, and a plan that calls one
has no bound there, as before. The 0.11.0 changelog said that these were required too
([#5994](https://github.com/AlexanderNenninger/sverify/issues/5994)). DuckDB, Polars and Spark
report the same bounds.
