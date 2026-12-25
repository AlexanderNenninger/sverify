### Known issue: a column of NULLs beside a constant text

A constant text beside a column that holds only `NULL`s can come back as a number on DuckDB and
Spark, in a proved plan ([#5630](https://github.com/AlexanderNenninger/sverify/issues/5630)):

- With Ibis, if one step sets a column to `ibis.null()` and a later one puts the text beside it:
  `n.fill_null("007")` over `t.mutate(n=ibis.null())` gives 7. Give the `NULL` its type,
  `t.mutate(n=ibis.null("string"))`.
- In SQL, if a query with a subquery contains the same `CASE` of nothing but `NULL`s twice, as in
  `coalesce(x, x, '007')` where `x` is
  `CASE WHEN a = 9 THEN NULL::VARCHAR WHEN a = 8 THEN NULL END`. Write `NULL::VARCHAR` in its place.
