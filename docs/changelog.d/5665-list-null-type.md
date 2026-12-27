### A list of NULLs joined with text keeps its element type

`list_append([CAST(NULL AS VARCHAR)], [NULL, 'mid'][2])` was proved, but the SQL `Report.to_sql("duckdb")` and `run` wrote for it joined a list of `VARCHAR` with one of `BIGINT`, and DuckDB refused it. The writer now types a list of only NULLs, and the empty list under a computed element, as the list it is joined with ([#5665](https://github.com/AlexanderNenninger/sverify/issues/5665)).
