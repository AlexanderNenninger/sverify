### SQL lift: a misspelt column in `* EXCLUDE` is refused

A name in a star's `EXCLUDE`, `EXCEPT` or `REPLACE` that is no column of the star was ignored: `SELECT * EXCLUDE (sssn) FROM t` was proved and kept the column `ssn`, in DuckDB SQL and Spark SQL. The query is refused now, with the closest column's name, as DuckDB and Spark reject it ([#5408](https://github.com/AlexanderNenninger/sverify/issues/5408)). A name that such lists give twice is refused too. If a pipeline uses these forms, check that its output has the columns you meant: `report.output` lists them.
