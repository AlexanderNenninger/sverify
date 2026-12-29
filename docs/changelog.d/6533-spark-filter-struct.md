### On Spark, a refresh with a filter runs over a source with a struct column

The first refresh of a step such as `SELECT k FROM w WHERE k > 0` stopped with `no Spark type for struct<…>` if the source had a struct column or a list of structs, though the step never names it ([#6533](https://github.com/AlexanderNenninger/sverify/issues/6533)). Beside a map with struct values, it added up the source's rows in the driver's memory, with a warning. Both now run in Spark, as on DuckDB and Polars. A step that reads such a column is still refused on Spark.
