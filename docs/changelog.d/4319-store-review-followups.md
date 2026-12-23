### Incremental refreshes: follow-ups from review

- A state's column may be named `__row` or `__k0`; Arrow refused it as an ambiguous key.
- A view by an integer bucket whose last bucket ends past the column's type recomputes, where planning the range raised.
- On Spark Connect, `spark.sql.shuffle.partitions` may be `auto`, as on Databricks.
- A refresh warns where a changed node rebuilds its sink from a source that may forget rows, such as `from_query`, and its report says how many stored rows the result lacks ([#5138](https://github.com/AlexanderNenninger/sverify/issues/5138)). It does so too where the node's output columns change in the same step as an upgrade.
- A node whose contract was removed no longer replaces final time buckets that only its sink holds when a source's schema changes incompatibly. The refresh raises `SinkKept` and writes nothing ([#5172](https://github.com/AlexanderNenninger/sverify/issues/5172)).
- The warning about a sink that may store a row twice after a restart ([#5222](https://github.com/AlexanderNenninger/sverify/issues/5222)) also covers a node with a `sverify.sql` step that gives or reads doubles.
