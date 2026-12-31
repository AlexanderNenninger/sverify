A source column or a result column named `__weight` is now refused in every case, such as `__Weight` ([#6778](https://github.com/AlexanderNenninger/sverify/issues/6778)). Rename a source column in the source, and a result column in the query.

On Polars and Spark, and in a recomputed node on DuckDB too, an earlier release could store the rows of such a source more or fewer times than the source has them. If a sink holds such rows, rename the column in the source and write the node to a new sink.
