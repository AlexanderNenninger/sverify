### A `NULL` keeps its type as a grouping key and in an aggregate

`SELECT max(NULL::DATE) OVER () AS o FROM t` was `PROVED` and then refused when
it ran, with "max of this type is not supported", and so was a `max`, `min`,
`sum` or `avg` over a subquery's typed `NULL` column. All of them run now. A
typed `NULL` in a list, as in `SELECT (NULL::BIGINT[])[1] AS o, count(*) FROM t
GROUP BY 1`, came back as text from a grouping
([#6709](https://github.com/AlexanderNenninger/sverify/issues/6709)).

A list of nothing but typed `NULL`s was written as a list of `BIGINT`, so text
beside one of its elements was read as a number: over a subquery's
`[NULL::VARCHAR] AS x`, `coalesce(x[1], '007')` was `PROVED` and gave 7 on
DuckDB ([#6760](https://github.com/AlexanderNenninger/sverify/issues/6760)).

A Delta or Iceberg table whose query groups by a typed `NULL` is computed again
once. `any_value`, `first`, `last`, `arg_min` and `arg_max` of a `NULL::SMALLINT`
or `NULL::INTEGER` are a `BIGINT`, as they are of such a column.
