### A plan that follows its input's row order reads files with deleted rows or partitions in file order

On DuckDB, a plan that follows its input's row order, such as a `LIMIT` without `ORDER BY`, ran over a copy of the table whose rows came from a join when the scan had deleted rows or partition columns. DuckDB inserted those rows in any order, so the rows returned changed from run to run ([#6109](https://github.com/AlexanderNenninger/sverify/issues/6109)). The copy is now ordered by the file's place in the scan and the row's position in the file.
