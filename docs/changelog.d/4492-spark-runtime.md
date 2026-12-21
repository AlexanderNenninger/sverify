### Spark runs read their own tables and refuse a session that changes the SQL's settings

On Spark, a run now reads each table through a view of its own, so a run beside it on the same session can no longer supply its rows (#4492). `sverify_spark.engine.run` and `run_df` refuse a session whose ANSI mode, timestamp type, time zone, case sensitivity or string-literal settings differ from `SPARK_CONF`, as a report's run already did.
