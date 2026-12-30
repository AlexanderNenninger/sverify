### Breaking: a number inside a list, a struct or a map is stored in the report's type

A new table, or a column new to one, now follows `report.output` for the numbers inside a nested column too ([#6500](https://github.com/AlexanderNenninger/sverify/issues/6500)). Polars and Spark stored a list of `FLOAT` as a list of `DOUBLE`, and Polars the numbers inside a struct as `DOUBLE` and `BIGINT`, where DuckDB stored the type of the source. A column that a table already has keeps its type. A value that the type can't hold stops the write, at any depth.
