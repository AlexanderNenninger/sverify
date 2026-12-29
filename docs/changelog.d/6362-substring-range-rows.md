### Plans with `substring` can be `proved` on DuckDB, Polars and Spark

Each engine's profile now says what the engine does with a `substring` offset
outside `[-2³², 2³²)`, from its recorded fact
([DuckDB](../engines/duckdb/facts/duckdb-substring-range.json),
[Polars](../engines/polars/facts/polars-substring-range.json),
[Spark](../engines/spark/facts/spark-substring-range.json)). A route for a plan
with a `substring` was always `tested`, because no row said so. It is now
`proved` where nothing else in the plan is only tested
([#6362](https://github.com/AlexanderNenninger/sverify/issues/6362)).
