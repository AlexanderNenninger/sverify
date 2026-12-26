### A column of NULLs no longer types the value beside it

A constant text beside a column that holds only `NULL`s, as in `n.fill_null("007")` over
`t.mutate(n=ibis.null())`, came back as the number 7 on DuckDB and Spark, in a proved plan. The
checker now writes the `NULL` itself in the column's place, with the type of the value beside it,
and has a proof that this keeps the plan's rows
([#5630](https://github.com/AlexanderNenninger/sverify/issues/5630)). An expression that would
still mix two types stops with a message that names the column.

In Ibis, `lag` and `lead` over such a column converted a default of another type to an integer:
`t.n.lag(1, "007")` gave 7, and a default of 2.5 gave 2. They are refused now, with the type to give
the column.

A typed `NULL` alone in a result column keeps its width: `NULL::BIGINT AS c` is a `BIGINT`
column, where it was a `TINYINT`.

A `UNION ALL` whose first input has a typed `NULL` column takes the column's type from the other
input. Before, `round`, `max` or `sum` over it was proved and then stopped on DuckDB, and a
`BIGINT` column was read as 8 bits wide
([#6190](https://github.com/AlexanderNenninger/sverify/issues/6190)).
