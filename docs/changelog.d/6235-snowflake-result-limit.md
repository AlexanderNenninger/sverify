### Snowflake: a limit on a result's rows

A run on a Snowflake session where [`ROWS_PER_RESULTSET`](https://docs.snowflake.com/en/sql-reference/parameters#rows-per-resultset) isn't 0 is now refused, since the limit may cut the rows a run fetches. Snowflake's documentation doesn't say whether it applies to the Python connector, and no run with missing rows is known. The error names the `ALTER SESSION SET` that lifts the limit. A connection that sverify opens itself sets no limit ([#6235](https://github.com/AlexanderNenninger/sverify/issues/6235)).
