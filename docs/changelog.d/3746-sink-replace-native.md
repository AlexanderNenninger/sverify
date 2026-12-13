### Sinks replaced by the engine

- A Delta or Iceberg sink's first write, and every write that replaces its
  rows, now commits Parquet files the node's engine writes, on DuckDB,
  Polars and Spark. The state no longer comes back to the Python process,
  so a replace after a conflict or a deploy takes no driver memory for it
  ([#3746](https://github.com/AlexanderNenninger/sverify/issues/3746)).
- A sink's file statistics come from the files' footers. A Spark-written
  sink records no bounds for double columns, since Spark's footers give NaN
  as their maximum.
- `Runtime` gains `write_files` and `footer_bounds`, and the engine
  packages import `sverify.profiles.probed_footer_type`. `PLUGIN_API` is
  15: engine packages need the same release.
- A DuckDB-written sink records no bounds for double columns: DuckDB takes
  -0.0 and 0.0 as equal, so its maximum over both may be -0.0, which Iceberg
  and delta-rs order below 0.0.
