### A join written with commas is hashed, and filters read files less

`FROM t, u WHERE t.a = u.a AND t.b = u.b` compared every pair of rows on DuckDB
and Spark: three tables of 4,000 rows took two minutes on DuckDB, and now take
0.005 seconds ([#5519](https://github.com/AlexanderNenninger/sverify/issues/5519)).
Of the 22 TPC-H queries at scale factor 0.3, 15 ran for more than 20 seconds on
DuckDB, and 13 of them now take 11 to 290 milliseconds (2 threads on a Ryzen 5 3600X).
The conditions of a `WHERE` now stand on their own in the written SQL, so an
engine also compares them with a file's statistics: a filter on a range of dates
and one on another column reads only the row groups it needs. On DuckDB a
filter no longer lets a join's key be computed on another column, where it
could overflow
([#5469](https://github.com/AlexanderNenninger/sverify/issues/5469)). Stored
nodes keep their rows and are not computed again.
