### The route to DuckDB and Spark refuses a plan with a lambda

A plan with a lambda over a list, such as Ibis's `t.l.map(...)`, was reported as able to run on
DuckDB and Spark, whose SQL writer has no form for it. Only the run refused. The route now says
so, with the same reason. Polars runs these plans
([#5607](https://github.com/AlexanderNenninger/sverify/issues/5607)).
