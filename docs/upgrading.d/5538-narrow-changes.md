### Some stored tables are computed again

This release corrects the result of some queries that 0.12.0 or 0.12.1 may have stored
wrongly. The first refresh with it computes such a node again, and `started` in the refresh's
report says `sverify changed what this plan computes`, with the issue. Every other
node resumes as before. These queries are touched, on every engine, also where the
engine computed them right:

- A query that casts a column or an expression to `float64` and reads a table with a
  `float32` column, also one that the query doesn't use
  ([#5538](https://github.com/AlexanderNenninger/sverify/issues/5538)).
- A query that has an aggregate or a window function and adds, subtracts, multiplies or
  negates integers, over a table with an integer column narrower than `BIGINT`. Arithmetic
  on the result of a subquery, a join or another calculation counts whatever its type, also
  if the query doesn't use the narrow column
  ([#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). `DISTINCT`,
  `UNION`, `INTERSECT` and `EXCEPT` count as aggregates.
- A query with a `CASE`, `if`, `coalesce`, `nullif`, `greatest` or `least` of a `NULL`
  and a value that isn't an integer, where the `NULL` stands beside a subquery in the
  select list. On DuckDB and Spark such a node could store the text `'007'` as the number 7
  and `TRUE` as 1; the column has its own type after the refresh
  ([#5504](https://github.com/AlexanderNenninger/sverify/issues/5504)).

One cast of a `float32` is still wrong on DuckDB: where the cast stands on
`greatest`, `least`, `any_value` or `arg_max` of `float32` columns, as in
`greatest(f, g)::DOUBLE * least(f, g)::DOUBLE`, the engine computes in single precision
([#5572](https://github.com/AlexanderNenninger/sverify/issues/5572)). Cast the columns
themselves instead, `greatest(f::DOUBLE, g::DOUBLE)`.

A condition that sets rows aside (`on_violation="quarantine"`) is touched in the
same cases, and its node is computed again too.

Some touched nodes can't be computed again without a risk to rows that only the
table holds, and the refresh stops with a `SinkKept` error before it writes:

- a node whose time buckets are final (`arrives_within`);
- a node over a source that may forget rows, such as `from_query`, if a stored row
  isn't in the new result. A corrected row looks the same as a lost one, so this
  stops also where the source still has every row.

Write such a node to a new sink, and keep the old table until you have compared the
two.

0.12.1 already computed the first kind of query right
([#5538](https://github.com/AlexanderNenninger/sverify/issues/5538)), but the record of a
table that it wrote from the start looks like that of one that 0.12.0 began. So it is treated the
same: its node is computed again once, with the same rows, or stops in the two cases above
and needs a new sink.
