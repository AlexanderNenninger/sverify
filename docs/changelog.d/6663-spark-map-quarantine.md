### Spark refuses a map column under a quarantine at the first refresh

With `on_violation="quarantine"` or `"hold"`, sverify tells a source's rows apart by every column, and Spark can't compare
maps. So a node on Spark over a source with a map column stopped at the first refresh where a row that it had kept was deleted
or its key came again, with Spark's `AnalysisException`, and couldn't go on. It now stops at the first refresh with an `UnsupportedError` that names the
column, also where the map is inside a list or a struct ([#6663](https://github.com/AlexanderNenninger/sverify/issues/6663)).
A job that has only added rows or set new ones aside so far stops too, at its next start. Its sink
and quarantine table stay as they are and can still be read. Use `on_violation="error"`, drop the column before the
source, or run the node on DuckDB or Polars.
