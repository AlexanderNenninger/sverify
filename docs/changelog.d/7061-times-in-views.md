### A view with a time-of-day column works on Polars and Spark

Polars and Spark hold times of day in nanoseconds, and sverify took their type over. A pipeline's view with such a column refreshed there, and then `to_arrow()` stopped with `times in nanoseconds … are not supported`. An `IcebergSink` stopped before its first write. Views, runs and Iceberg tables now hold microseconds on every engine, in lists, maps and structs too. `Report.run` gives `time64[us]` on Polars and Spark, as on DuckDB, where it gave `time64[ns]`, and so does `sverify.engines.run_sharded`.

A time with digits below a microsecond is still refused, and so is a time in a `DeltaSink`: Delta has no such type ([#7061](https://github.com/AlexanderNenninger/sverify/issues/7061)).
