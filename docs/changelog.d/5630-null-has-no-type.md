### A column of NULLs no longer types the value beside it

A constant text beside a column that holds only `NULL`s, as in `n.fill_null("007")` over
`t.mutate(n=ibis.null())`, came back as the number 7 on DuckDB and Spark, in a proved plan. The
checker now writes the `NULL` itself in the column's place, with the type of the value beside it,
and has a proof that this keeps the plan's rows
([#5630](https://github.com/AlexanderNenninger/sverify/issues/5630)). An expression that would
still mix two types stops with a message that names the column.

A typed `NULL` alone in a result column keeps its width: `NULL::BIGINT AS c` is a `BIGINT`
column, where it was a `TINYINT`.
