### Plans with date arithmetic can be `proved` on DuckDB, Polars and Spark

Each engine's profile now says what the engine does past 0001-01-01 and
9999-12-31, from its recorded fact
([DuckDB](../engines/duckdb/facts/duckdb-date-range.json),
[Polars](../engines/polars/facts/polars-date-range.json),
[Spark](../engines/spark/facts/spark-date-range.json)): it computes a date there,
where the portable semantics raises. A route for a plan that adds days, months or
an interval was always `tested`, because no row said so. It is now `proved` where
nothing else in the plan is only tested
([#6362](https://github.com/AlexanderNenninger/sverify/issues/6362)).
