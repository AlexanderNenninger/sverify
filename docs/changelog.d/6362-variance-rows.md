### Plans with a variance or standard deviation can be `proved`

Each engine's profile now says whether `variance` and `stddev` are the sample's
or the population's, and what they give for too few values. A route for a plan
with one was always `tested`, because no row said so. It is now `proved` where
nothing else in the plan is only tested. On DuckDB, such a route has the class
`shim`: it names the guard for `NaN` that the written query always had.

With `semantics="duckdb"`, a variance or standard deviation is no longer
refused because "duckdb may raise at stat_degenerate". `var_pop` and
`stddev_pop` still need a column that holds no `NaN` or infinity: DuckDB gives 0
for a single one, and the refusal now says so
([#6362](https://github.com/AlexanderNenninger/sverify/issues/6362)).
