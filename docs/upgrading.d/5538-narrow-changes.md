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
  negates integers, if a type narrower than `BIGINT` occurs in it: a column of a table it
  reads, used or not, or a cast, as in `max(j::INTEGER::BIGINT + j)`. Arithmetic on the
  result of a subquery, a join or another calculation then counts whatever its type
  ([#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). `DISTINCT`,
  `UNION`, `INTERSECT`, `EXCEPT` and `NOT IN` count as aggregates.
- A query with a `CASE`, `if`, `nullif`, `greatest` or `least` of a `NULL` and another value,
  if sverify can't tell from the plan that both have one type
  ([#5504](https://github.com/AlexanderNenninger/sverify/issues/5504)). It can for most queries:
  `sum(a) / nullif(sum(b), 0)`, `nullif(trim(s), '')`, `CASE WHEN c THEN a / b END` and
  `x IN (SELECT …)` aren't touched. Division by a sum of decimals over a window,
  `a / nullif(sum(d) OVER (…), 0)`, is. On DuckDB and Spark such a node could store the text
  `'007'` as the number 7, and on DuckDB `TRUE` as 1; the column has its own type after the
  refresh.

A query that casts a computed `float32` to `float64` is computed again too, and `started`
says `the plan changed`: the cast stands on `greatest`, `least`, `any_value`, `first`,
`arg_max` or `quantile_disc` of a `float32`, or on a subquery's column that holds one, as in
`greatest(f, g)::DOUBLE * least(f, g)::DOUBLE`
([#5572](https://github.com/AlexanderNenninger/sverify/issues/5572)). A right table among
them is computed again as well. A table that Polars or Spark wrote was right. One that DuckDB
wrote can be wrong only where the query does arithmetic (`+`, `-`, `*`, `/`) between two
values that are `float32` before the cast: the engine computed it in single precision, about
7 digits. The value alone, a comparison, and arithmetic with a constant, an integer or a
`float64` column were right.

A condition that sets rows aside (`on_violation="quarantine"`) is touched in the
same cases, and its node is computed again too.

Some touched nodes can't be computed again without a risk to rows that only the
table holds, and the refresh stops with a `SinkKept` error before it writes:

- a node whose time buckets are final (`arrives_within`);
- a node over a source that may forget rows, such as `from_query`, if a stored row
  isn't in the new result. A corrected row looks the same as a lost one, so this
  stops also where the source still has every row.

If the table can't be wrong by the lists above, keep it as it is. If it could be, write the
node to a new sink, and keep the old table until you have compared the two.

A table that 0.12.1 wrote from the start has the right rows for the `float32` queries (#5538).
It may hold wrong rows, as one that 0.12.0 wrote may, for the integer queries (#5543) if
Polars wrote it, for those with a `NULL` (#5504) if DuckDB or Spark did, and for a computed
`float32` (#5572) if DuckDB did. Its record looks
like that of a table that 0.12.0 began, so it is treated the same in each case: its node is
computed again once, or stops in the two cases above and needs a new sink.
