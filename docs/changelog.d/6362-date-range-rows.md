### More plans with date arithmetic are `proved` on DuckDB, Polars and Spark

Each engine's profile now says what the engine does when date arithmetic leaves
0001-01-01 to 9999-12-31, where the portable semantics raises: it computes a value
or raises, by its recorded fact
([DuckDB](../engines/duckdb/facts/duckdb-date-range.json),
[Polars](../engines/polars/facts/polars-date-range.json),
[Spark](../engines/spark/facts/spark-date-range.json)). Without that, a route was
`tested` for every plan that adds days or months to a date, adds months to a
timestamp, takes the difference of two dates or puts dates into buckets. It is now
`proved` where nothing else in the plan is only tested. A plan that adds an
interval of days or less to a timestamp was not affected
([#6362](https://github.com/AlexanderNenninger/sverify/issues/6362)).
