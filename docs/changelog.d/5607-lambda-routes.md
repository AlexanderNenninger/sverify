### The route to DuckDB and Spark refuses a plan their writer can't read

A plan with a lambda over a list, such as Ibis's `t.l.map(...)`, or with a struct column was
reported as able to run on DuckDB and Spark, whose SQL writer has no form for it. Only the run
refused. The route now says so, with the same reason, and `to_sql` raises `RouteError` where it
raised `UnsupportedError`. `sverify refresh` of such a node exits 4 (refused), not 3. Polars runs plans with a lambda
([#5607](https://github.com/AlexanderNenninger/sverify/issues/5607)).
