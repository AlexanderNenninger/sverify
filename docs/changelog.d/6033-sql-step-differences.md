### A report on an `sv.sql` step lists its differences from DuckDB

`Report.dialect_differences` was empty for SQL read with `sv.sql`, so a `proved` report didn't say where the result isn't DuckDB's. It now lists the same differences as for the query as text, and also those in Ibis's own `Table.sql` and in a SQL condition on an Ibis transformation ([#6033](https://github.com/AlexanderNenninger/sverify/issues/6033)). The verdicts and the rows stay the same.
