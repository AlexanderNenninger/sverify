### As-of joins on Spark run as a union and one window

- On Spark, `sv.asof_join` and a lifted `ASOF JOIN` run as a union of both
  tables and one window, still in one sorted pass
  ([spark-asof-union-window](../engines/spark/facts/spark-asof-union-window.json)).
  Spark 4.3's own `ASOF JOIN` is not used: it reads a key group again for
  each left row, so a join with many rows per `by` group does not finish
  ([spark-asof-join-scan](../engines/spark/facts/spark-asof-join-scan.json),
  [#3933](https://github.com/AlexanderNenninger/sverify/issues/3933)). Your
  own Spark session no longer needs `spark.sql.join.asofJoin.enabled`.
