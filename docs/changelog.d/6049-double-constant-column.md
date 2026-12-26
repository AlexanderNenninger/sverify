### A sum over a column that holds a double constant is right on DuckDB and Spark

`SELECT sum(z) FROM (SELECT CAST(3.5 AS DOUBLE) AS z FROM t)` over three rows gave 10, not 10.5,
in a `proved` plan. The SQL writer took the constant for an integer, and wrote an integer sum.
Every `SUM` over such a column was affected: grouped, `DISTINCT`, with a `FILTER`, or as a window
function, also where the constant came from a joined row or from both inputs of a union. Polars
was right. Release 0.11.0 has the bug too
([#6049](https://github.com/AlexanderNenninger/sverify/issues/6049)).

- Arithmetic, `AVG`, `abs`, `round` and other steps over such a column run now. They were refused
  with `CAST to DOUBLE needs an integer, not float`. So were `year`, `date_trunc` and a month
  added to a column that holds a constant date.
- On Spark, a cast to `BIGINT` of a column that holds a constant timestamp is refused, as it is for
  every other timestamp column.
- The first refresh after the upgrade computes a sink again if its plan has a `SUM` and a double
  constant that a column may hold. Other sinks resume.
