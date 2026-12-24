### `to_sql` keeps the cast of a FLOAT column to DOUBLE

A plan that casts a float32 column to DOUBLE lost the cast in the SQL, so
`f::DOUBLE + g::DOUBLE` over two FLOAT columns ran in single precision in DuckDB
(as far back as 0.10.0) and gave another value than the proved plan (and a filter on it could
return another row). The SQL now keeps the cast, also for a column that is only
passed on. Spark and Polars computed these right, and the Spark text now carries
the cast too, with the same values. Results of queries with such a cast can differ from before. A plan's
digest does not change, so a stored table resumes, and rows it already holds stay as they are.
To have every row computed again, write the node to a new sink and keep the old
table until you've compared them, since the source may no longer have every row
([#5538](https://github.com/AlexanderNenninger/sverify/issues/5538)).
