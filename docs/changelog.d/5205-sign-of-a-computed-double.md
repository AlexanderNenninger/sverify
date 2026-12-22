### The sign of a difference from a rounded double is no longer taken as proved on the engines

With `x` at most 0.1, `0.1 - AVG(x) >= 0` holds of the exact mean, but DuckDB and Polars round
the mean of three values of 0.1 up and return -1.4e-17. Sverify ran such a plan and reported the
postcondition as proved. It now refuses the route, as it does for `AVG(x) <= 0.1`; use
`sv.approx`, or state a tolerance. A sign that the engines do keep still runs: that of a `SUM`,
`AVG` or variance itself, and through a negation, a factor of known sign, a sum of terms of one
sign, `ABS`, `COALESCE`, `GREATEST` and `LEAST`, as in `total * 2 >= 0`, whose evidence on an
engine is now `tested`. With `x` at least 0.01, `SUM(x) > 0` and `AVG(x) > 0` now run without a
row cap as well
([#5205](https://github.com/AlexanderNenninger/sverify/issues/5205)).
