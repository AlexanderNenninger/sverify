### Deletion vectors on Delta tables

Another tool may delete rows of a `DeltaSink`'s table with a deletion vector, as Spark and Databricks do, while the job goes on. The next
refresh on DuckDB then stored the other rows of that file twice and brought the deleted ones back
([#6909](https://github.com/AlexanderNenninger/sverify/issues/6909)). delta-rs now writes the changes of such a table, as it did on Polars and Spark.

A `DeltaSource` whose table gets such rows back, for example by a `RESTORE`, no longer reports the batch as one of 0 rows.
