### A variance or covariance of values DuckDB may overflow is refused

With `semantics="duckdb"`, a plan such as `var_samp(a)` over `a = avg(x)` was
proved although `x` could be near the largest double. DuckDB's own `avg` may
overflow there to infinity, and the variance is then `NaN`, where the plan's
value is a number. The run stopped with an error in the case we tried. The
report now refuses such a plan and says which bounds help. A `SUM` of values
below about 1e38 needs no row cap. State one with `sv.max_rows` for a `SUM`
over a window, and for a sum of sums or of products whose values may reach
about 1e20: without it these are now refused too. A population
variance of averages whose columns are bounded well below that limit is no
longer refused
([#6644](https://github.com/AlexanderNenninger/sverify/issues/6644)).
