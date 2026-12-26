### A refresh on Spark stops where a file of the state it wrote is missing or damaged

On Spark, a view's state is Parquet files. If one of the files that a refresh had just written was cut to 0 bytes, gone, or unreadable with `spark.sql.files.ignoreMissingFiles` on, Spark left it out without an error, and the refresh lost its rows ([#5855](https://github.com/AlexanderNenninger/sverify/issues/5855)). The same could happen on a cluster whose driver sees only some of the files.

- Spark now counts the rows while it writes them, and the refresh stops with an `OSError` where the files hold another number. The count costs about 10 ms for each write and no second pass over the data.
- On a cluster, set `SVERIFY_STATE_LOCATION` to a location that the driver and every executor read and write.
- A file that is damaged after its refresh isn't found this way.
