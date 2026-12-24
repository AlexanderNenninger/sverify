### SQL lift: a column with and without quotes is one column

A query can write a column with quotes in one place and without in another. With several grouping sets, `GROUPING SETS ((a, b), ("a"))` counted two columns: the query was proved, and the rows of the second set had NULL instead of the value of `a` ([#5382](https://github.com/AlexanderNenninger/sverify/issues/5382)). It now gives DuckDB's rows. A plain `GROUP BY "a"` beside `SELECT a` was refused, and is read now.
