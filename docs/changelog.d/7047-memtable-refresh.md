### Pipelines: an `ibis.memtable` with other columns than integers refreshes on Polars

On Polars, a pipeline that joins an `ibis.memtable` with a string, date, timestamp, boolean, double, decimal or list column stopped at its first incremental refresh, with an error such as `union column 1 of String and Int64`. It now refreshes as on DuckDB and Spark ([#7047](https://github.com/AlexanderNenninger/sverify/issues/7047)). On every engine, the refresh of such a join no longer reads the other input's old rows.
