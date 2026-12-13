### As-of joins on Spark run as a union and one window

- On Spark, `sv.asof_join` and a lifted `ASOF JOIN` run as a union of both
  tables and one window, still in one sorted pass
  ([spark-asof-union-window](../engines/spark/facts/spark-asof-union-window.json)).
  Spark 4.3's own `ASOF JOIN` is not used: it reads a key group again for
  each left row, so a join with many rows per `by` group does not finish
  ([spark-asof-join-scan](../engines/spark/facts/spark-asof-join-scan.json),
  [#3933](https://github.com/AlexanderNenninger/sverify/issues/3933)). Your
  own Spark session no longer needs `spark.sql.join.asofJoin.enabled`.
- Known limit on Spark: over Arrow tables of about a million rows a side,
  an as-of join runs out of the default 1 GB heap of sverify's session.
  Spark computes the join's first step on the driver for a table the driver
  holds
  ([#4117](https://github.com/AlexanderNenninger/sverify/issues/4117)). Set
  `SVERIFY_MEMORY_LIMIT` to raise it. A table Spark reads from files is not
  affected.
