### SQL lift: a `RENAME` of a name that is no column is refused

A name in a star's `RENAME` that is no column of the star is refused, with the
closest column's name, as in `EXCLUDE`, `EXCEPT` and `REPLACE`. DuckDB runs
`SELECT * RENAME (zz AS y) FROM t` and changes nothing, and 0.12.1 reads it as
DuckDB does ([#5408](https://github.com/AlexanderNenninger/sverify/issues/5408)).
If a pipeline uses this form, delete the `RENAME`.
