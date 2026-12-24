### A FULL JOIN beside a ROLLUP keeps its columns' types

An integer column of a `FULL JOIN` could come back as text on DuckDB where the
query also had a `ROLLUP`, `CUBE`, `GROUPING SETS` or a `SELECT` of `NULL`s of
other types, and the plan was proved. `max`, `ORDER BY` and `LIMIT` then compared
as text: the largest of 9 and 10 was `'9'`
([#5398](https://github.com/AlexanderNenninger/sverify/issues/5398)). Polars
refused such a run. The rows the join pads now have its own columns' types.
