### A text beside a NULL is no longer read as a number

A `CASE`, `if`, `coalesce`, `nullif` or `greatest` of a `NULL` and a text literal could
return the text as a number on DuckDB and Spark, under a proved verdict, where
the same select list has a subquery:
`SELECT CASE WHEN a = 1 THEN NULL ELSE '007' END AS c, (SELECT max(a) FROM u) AS k FROM t`
gave 7 ([#5504](https://github.com/AlexanderNenninger/sverify/issues/5504)).
`TRUE` became 1 on DuckDB, and a date or a text that is no number stopped the
run. The `NULL` now has the type of the other branch. 0.11.0 and 0.12.0 behave
as described. Polars refused such a run and still does.
