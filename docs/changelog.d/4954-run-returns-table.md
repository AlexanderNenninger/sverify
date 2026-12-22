### `sverify.engines.run` always returns an Arrow table

`run` no longer takes `keep`, which returned the engine's own state handle (a resident DuckDB table, a lazy Polars or Spark frame) that nothing public consumes. The incremental store keeps its internal runner ([#4954](https://github.com/AlexanderNenninger/sverify/issues/4954)).
