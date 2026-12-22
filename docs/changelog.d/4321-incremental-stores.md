### Incremental refreshes: engine stores

- A pipeline whose first view runs on Polars or Spark updates a later DuckDB view in place, where its refresh raised `NotImplementedError`.
- A retention view on Polars or Spark that falls back to recomputing refreshes, where it raised an `AttributeError`.
- DuckDB no longer attaches a Spark state whose parts it can't read.
- A view with no merge plan on a Spark cluster or Connect session is refused on its first refresh, also when it resumes from a sink, as every later refresh refuses it.
- Spark Connect sessions write state parts, where the write called `sparkContext`.
- A view keyed by a bucket of an instant's UTC wall clock recomputes the touched buckets over every row, where planning the range raised.
- Deleting from a sealed DuckDB input under a MIN or MAX view keeps the input's remaining rows in DuckDB, where it read them all into Arrow.

Part of [#4321](https://github.com/AlexanderNenninger/sverify/issues/4321).
