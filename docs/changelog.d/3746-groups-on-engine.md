### Per-group state stays on the engine

- A maintained aggregate, `DISTINCT` or semi join keeps its state per group
  where the engine keeps the view's rows. A refresh reads only the groups
  its change touches, so the driver's memory no longer grows with the number
  of groups on Polars and Spark
  ([#3746](https://github.com/AlexanderNenninger/sverify/issues/3746)).
