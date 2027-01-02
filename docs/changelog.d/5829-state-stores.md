### Polars and Spark: clearer failures and settings of a view's state

- Polars refuses a URI in `SVERIFY_STATE_LOCATION` before it writes anything ([#5829](https://github.com/AlexanderNenninger/sverify/issues/5829)). Every refresh on it failed before, with a message that a directory lists no Parquet file, and left the state's files under the URI. Name a directory, or refresh on Spark.
- Two refreshes at once on one Spark session could leave one of sverify's settings on the session, such as `spark.sql.shuffle.partitions` ([#5847](https://github.com/AlexanderNenninger/sverify/issues/5847)). The last one to end now puts your value back.
- On Spark Connect with a URI as the state's location, a write that failed raised an error about the missing JVM in place of its own ([#5827](https://github.com/AlexanderNenninger/sverify/issues/5827)).
