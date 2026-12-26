### A sum over a column that holds a `DOUBLE` constant is no longer rounded

`SELECT sum(z) AS s FROM (SELECT CAST(3.5 AS DOUBLE) AS z FROM t)` over three rows gave 10 on DuckDB
and Spark, under a proved verdict; 10.5 is right
([#6056](https://github.com/AlexanderNenninger/sverify/issues/6056)). sverify took the constant for an
integer once an earlier step had put it in a column, and rounded the sum. Every `SUM` over such a
column did this: grouped, `DISTINCT`, with a `FILTER` or as a window function, also where the
constant came from a joined row, a `CASE` of constants or both inputs of a union. A constant such as 4.0 gave the
right number, as an integer. Polars was right, and so was a sum of a `DOUBLE` column or of an
expression with one, such as `sum(x * 0.5)`.

- Arithmetic, `AVG`, `abs`, `round` and other steps over such a column run now. They were refused
  with `CAST to DOUBLE needs an integer, not float`
  ([#6049](https://github.com/AlexanderNenninger/sverify/issues/6049)). So were `year`, `date_trunc` and a
  month added to a column that holds a constant date.
- A cast to `BIGINT` of a column that holds a constant timestamp gives the integer on DuckDB. It
  returned the timestamp itself, under a proved verdict
  ([#6106](https://github.com/AlexanderNenninger/sverify/issues/6106)). A table stored that way
  resumes and keeps its timestamp column: write the node to a new sink. On Spark the cast is refused,
  as for every other timestamp column.
- The first refresh computes the nodes that this can have touched again
  ([Upgrading](upgrading.md)).
