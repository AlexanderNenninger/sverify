### Large Arrow tables run on Spark's executors

- On Spark, an Arrow table of more than 1 MiB now reaches Spark as rows its
  tasks build, not as a relation the driver holds, which Spark's optimizer
  evaluates on the driver. An as-of join over two Arrow tables of a million
  rows a side, which ran out of the default 1 GB heap, takes about 10 s
  ([#4117](https://github.com/AlexanderNenninger/sverify/issues/4117)).
  Smaller tables reach Spark as before. Your session's own
  `spark.sql.execution.arrow.localRelationThreshold` is restored after each
  table.
