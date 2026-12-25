### Known issue: an Ibis column of untyped NULLs beside a constant text

If an Ibis query sets a column to `ibis.null()` in one step and puts a constant text beside it in a
later one, `n.fill_null("007")` over `t.mutate(n=ibis.null())` gives 7 on DuckDB and Spark in a
proved plan ([#5630](https://github.com/AlexanderNenninger/sverify/issues/5630)). Give the `NULL` its
type, `t.mutate(n=ibis.null("string"))`. SQL queries aren't affected.
