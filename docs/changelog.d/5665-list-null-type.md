### A list of NULLs joined with text keeps its element type

`list_append([CAST(NULL AS VARCHAR)], [NULL, 'mid'][2])` was proved, but the SQL `Report.to_sql("duckdb")` and `run` wrote for it joined a list of `VARCHAR` with one of `BIGINT`, and DuckDB refused it. The writer now types a list of only NULLs, and the empty list under a computed element, as the list it is joined with ([#5665](https://github.com/AlexanderNenninger/sverify/issues/5665)).

### Fixed: a nested list literal that starts with a list of `NULL`s keeps its values

`[[CAST(NULL AS DOUBLE)], [1.5]]` was `proved`, and its SQL for DuckDB returned `[[NULL], [2]]`; dates and timestamps came back as integers ([#6391](https://github.com/AlexanderNenninger/sverify/issues/6391)). Its SQL for Spark had the same fault. The writer took the type of the literal from its first list. 0.12.2 and earlier have the fault: if a query has such a literal, verify and run it again.
