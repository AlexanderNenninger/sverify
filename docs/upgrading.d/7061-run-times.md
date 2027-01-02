`Report.run` gives a time-of-day column as `time64[us]` on Polars and Spark, as on DuckDB.
It gave `time64[ns]` there, and so did `sverify.engines.run_sharded`. The values are the same
([#7061](https://github.com/AlexanderNenninger/sverify/issues/7061)).
