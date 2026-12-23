### A filtered aggregate no longer raises on a row its filter rejects

An engine can evaluate an aggregate's argument on rows its `FILTER` rejects, as in
`FIRST(x // y) FILTER (WHERE y <> 0)`. The query sverify writes now evaluates it, and its
own checks of it, on the kept rows only. Before, `FIRST` and `LAST` raised there on DuckDB
and Spark, and every filtered aggregate on Polars.

You meet this only with `unverified=True` and `check_requires=False`. A verified run still
asks for the condition on every row of the table
([#5105](https://github.com/AlexanderNenninger/sverify/issues/5105),
[#5315](https://github.com/AlexanderNenninger/sverify/issues/5315)).
