### Spark: a RANGE frame over a narrow integer key no longer raises

Spark computes a `RANGE` frame's bounds in the `ORDER BY` key's own type. With a `TINYINT`, `SMALLINT` or `INT` key, an offset past that type raised `CAST_OVERFLOW` on every input, and an edge row overflowed where the plan's bound doesn't. The Spark writer now orders such a frame by the key as a `BIGINT`, so Spark gives DuckDB's frames ([#4486](https://github.com/AlexanderNenninger/sverify/issues/4486)).
