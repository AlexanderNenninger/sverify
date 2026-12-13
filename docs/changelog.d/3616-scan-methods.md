### Scan descriptors group their own files

- `Scan` gains `partition_columns`, `partition_values`, `deleted_by_file`
  and `runs`, which the Polars and Spark scans called as copies of their own.
  The engine packages now call them, so `PLUGIN_API` is 18: engine packages
  need the same release
  ([#3616](https://github.com/AlexanderNenninger/sverify/issues/3616)).
