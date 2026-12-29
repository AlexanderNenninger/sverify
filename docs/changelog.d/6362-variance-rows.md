### Plans with a variance or standard deviation can be `proved`

Each engine's profile now says whether `variance` and `stddev` are the sample's
or the population's, and what they give for too few values. A route for a plan
with one was always `tested`, because no row said so. It is now `proved` where
nothing else in the plan is only tested. On DuckDB, such a route has the class
`shim`: it names the guard for `NaN` that the written query always had.

With `semantics="duckdb"`, a variance or standard deviation that can meet no
`NaN` or infinity is no longer refused because "duckdb may raise at
stat_degenerate"
([#6362](https://github.com/AlexanderNenninger/sverify/issues/6362)).
