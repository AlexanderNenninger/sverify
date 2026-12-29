### Plans with a correlation or covariance can be `proved`

Each engine's profile now says what `corr`, `covar_pop` and `covar_samp` give
for too few pairs and for a side whose values are all equal. A route for a plan
with one was always `tested`, because no row said so. It is now `proved` where
nothing else in the plan is only tested. On DuckDB, such a route has the class
`shim`: it names the guard that the written query always had.

With `semantics="duckdb"`, a covariance is no longer refused because "duckdb may
raise at stat_degenerate". A correlation is still refused, and the message now
gives the reason: DuckDB's own `corr` is `NaN` in cases where the portable
semantics gives `NULL` or a number
([#6362](https://github.com/AlexanderNenninger/sverify/issues/6362)).
