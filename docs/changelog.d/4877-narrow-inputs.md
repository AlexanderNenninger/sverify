### DuckDB computes narrower lists and files at the declared type

A run accepts a table whose column is narrower than the query declares it, such
as `float32` for a declared `float64`. DuckDB computed two such inputs in the
narrower type, so sums and products could have wrong last digits under a
`proved` verdict: the elements of a list, and a column of Parquet files handed
to `sv.connect().put` as a `Scan`. They are now cast to the declared type, as
the columns of an Arrow table already were, and so are lists in lists, a
struct's fields and smaller decimals
([#4877](https://github.com/AlexanderNenninger/sverify/issues/4877)). A result
stored from such an input keeps its rows until it is recomputed. Polars gave
the right rows.
