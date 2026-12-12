### Polars and Spark read their state parts themselves

Matching rows, weights, deletes of missing rows, duplicate keys and row counts over a Polars or Spark state run on the engine's own frames, and only the rows the change names come back to the process. A state under a URI that only the executors reach, such as `hdfs://`, works for these checks too ([#3747](https://github.com/AlexanderNenninger/sverify/issues/3747)).

`Backend` gains the abstract method `duplicates`, so an engine's store built against the old interface no longer instantiates. `PLUGIN_API` is 10: engine packages need the same release.
