### A constant beside a NULL is no longer read as a number

A text constant beside a `NULL` could come back as a number on DuckDB and Spark, under a
proved verdict ([#5504](https://github.com/AlexanderNenninger/sverify/issues/5504)):

- With Ibis, an `ifelse` or `cases` whose first result is an untyped `NULL` and whose only
  other result is a constant: `ibis.ifelse(t.b, None, "007")` gave 7.
- In SQL, a `CASE`, `if`, `coalesce` or `nullif` of a `NULL` and a constant, where the same
  select list has a subquery:
  `SELECT CASE WHEN a = 1 THEN NULL ELSE '007' END AS c, (SELECT max(a) FROM u) AS k FROM t`
  gave 7.

`TRUE` became 1 on DuckDB and stopped the run on Spark; a date, or a text that is no
number, stopped it on both. The `NULL` now has the type of the other result. A column in
place of the constant was right. Also with Ibis, `t.a.nullif(ibis.null("float64"))` over an
integer column gave doubles, which round integers past 2^53; it gives integers now. 0.11.0,
0.12.0 and 0.12.1 behave as described. Polars refused the runs with a constant and still
does.
