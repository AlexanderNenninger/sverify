### Spark: a decimal cast to an integer past its range is a run-time check

A cast of a decimal to `BIGINT` (or a narrower integer) on Spark is now
truncated at 38 digits and range-tested before the cast, as on DuckDB. A value
outside the integer's range fires the plan's own check, "CAST to a 64-bit
integer out of range", so a refresh holds the node instead of ending in
Spark's `CAST_OVERFLOW` error. Values in range are unchanged
([spark-decimal-trunc-wide](../engines/spark/facts/spark-decimal-trunc-wide.json),
[#4665](https://github.com/AlexanderNenninger/sverify/issues/4665)).
