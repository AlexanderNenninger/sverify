### A Polars `AVG` of doubles is Polars's `mean`

- The plan no longer wraps a double `AVG` in a `COUNT` and `CASE` guard on
  Polars: Polars's `mean` of no values is `NULL` under the streaming engine
  ([polars-mean-empty](../engines/polars/facts/polars-mean-empty.json)), so
  `empty_group_aggregates` now applies only to the aggregates an engine
  renders through a sum: `SUM`, `array_agg` and the integer `AVG`
  ([#3741](https://github.com/AlexanderNenninger/sverify/issues/3741)).
