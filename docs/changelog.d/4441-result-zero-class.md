- The model of `COVAR_*`, `CORR`, `VAR_*` and `STDDEV_*` on an engine allows a
  result of `-0.0` where it allows `0.0`. DuckDB and Polars return `-0.0` for a
  covariance whose products underflow
  ([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441)).
