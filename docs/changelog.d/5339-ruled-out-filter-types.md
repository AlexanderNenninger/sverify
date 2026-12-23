### A filter that keeps no row keeps the column types

Where a precondition or a constant rules every row out, such as `WHERE FALSE`,
the run replaced the query's input by an empty table of BIGINT columns. So
`SELECT s FROM t WHERE FALSE` could return its text column as a BIGINT, and
`coalesce(s, i::VARCHAR)` over such a filter was proved and then stopped with a
`BinderException` ([#5339](https://github.com/AlexanderNenninger/sverify/issues/5339)).
The input now stays under the filter `FALSE`, which the engines skip as well.
