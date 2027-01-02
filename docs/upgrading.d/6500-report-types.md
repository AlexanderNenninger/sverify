A sink gives the integer and float columns of a new table, and a column new to a table, the types in `report.output` ([#6500](https://github.com/AlexanderNenninger/sverify/issues/6500)). A Delta or Iceberg table that a pipeline wrote before keeps its columns' types, and nothing is computed again.

A new table, a function sink and your own `Sink` get other types than before in these cases:

| The column | Engine | Before | Now |
|---|---|---|---|
| A `SMALLINT` or `INTEGER` column of the source, or `min` of one | Polars, Spark | `BIGINT` | the source's type |
| `CAST(a AS INTEGER)` of a `SMALLINT` `a`, or a constant such as `1::SMALLINT` | every engine | `BIGINT` | the cast's type |
| A `FLOAT` column of the source | Polars, Spark | `DOUBLE` | `FLOAT` |
| A `FLOAT` inside a list, a struct or a map | Polars, Spark | `DOUBLE` in a list or a struct | `FLOAT` |
| A `SMALLINT` or `INTEGER` inside a struct | Polars | `BIGINT` | the source's type |
| `COALESCE(a, a)` of a `SMALLINT` `a` | DuckDB | `SMALLINT` | `BIGINT` |

To store a column at another integer type, cast it in the query: the report then gives the cast's type.

A node's `to_arrow()`, `to_polars()` and `to_pandas()` give these types too, on every engine ([#7090](https://github.com/AlexanderNenninger/sverify/issues/7090)). On Polars and Spark, an `INTEGER` column of the source is now an `int32` there, where it was an `int64`, and a `FLOAT` a `float32`. Two differences remain:

- `node.table` has the report's integer types, and a float column as the engine holds it: a `FLOAT` is a `float64` on Polars and Spark.
- A table that a pipeline wrote before keeps its types, which can be wider than those of `to_arrow()`.
