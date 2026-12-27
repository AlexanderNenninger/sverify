### Some stored tables are computed again

This release corrects the result of some queries that 0.12.0 or 0.12.1 may have stored
wrongly. The first refresh with it computes such a node again, and `started` in the refresh's
report says `sverify changed what this plan computes`, with the issue. Every other
node resumes as before. These queries are touched, on every engine, also where the
engine computed them right. Only a query that divides is touched on Polars alone:

- A query that casts a column or an expression to `float64` and reads a table with a
  `float32` column, also one that the query doesn't use
  ([#5538](https://github.com/AlexanderNenninger/sverify/issues/5538)).
- A query that has an aggregate or a window function and adds, subtracts, multiplies or
  negates integers, if a type narrower than `BIGINT` occurs in it: a column of a table it
  reads, used or not, or a cast, as in `max(j::INTEGER::BIGINT + j)`. Arithmetic on the
  result of a subquery, a join or another calculation then counts whatever its type
  ([#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). `DISTINCT`,
  `UNION`, `INTERSECT`, `EXCEPT` and `NOT IN` count as aggregates.
- A query that divides narrower integers at 64 bits, as in `a::BIGINT // b` over `INTEGER`
  columns, also where its rows were right
  ([#5552](https://github.com/AlexanderNenninger/sverify/issues/5552)). A Substrait plan
  whose 64-bit integer arithmetic states `overflow` as `SILENT` or `SATURATE` over narrower
  operands counts too. `started` says `the plan changed`, since this release writes these
  plans differently.
- A query with a `CASE`, `if`, `nullif`, `greatest` or `least` of a `NULL` and another value,
  if sverify can't tell from the plan that both have one type
  ([#5504](https://github.com/AlexanderNenninger/sverify/issues/5504)). It can for most queries:
  `sum(a) / nullif(sum(b), 0)`, `nullif(trim(s), '')`, `CASE WHEN c THEN a / b END` and
  `WHERE x IN (SELECT …)` aren't touched by this. Division by a sum of decimals over a window,
  `a / nullif(sum(d) OVER (…), 0)`, is. On DuckDB and Spark such a node could store the text
  `'007'` as the number 7, and on DuckDB `TRUE` as 1; the column has its own type after the
  refresh. For a constant beside an untyped `NULL`, and for Ibis's `nullif` with a `NULL` of
  another type than the column, `started` says `the plan changed` instead, since this release
  also reads that `NULL` differently.
- A query with `x NOT IN (SELECT …)`, with `x IN (SELECT …)` as a column, or with a number beside
  an untyped `NULL` next to a subquery. Its rows were right and stay the same. This release gives
  the `NULL` in its plan a type, so `started` says `the plan changed`.
- A query that divides, if its node runs on Polars and a `DOUBLE` occurs in the query: in a column
  of a table it reads, used or not, in a cast or in a constant. Dividing integers with `/` counts,
  since it casts them to `DOUBLE`. Polars rounded a quotient by a constant differently from DuckDB
  and Spark, in its last digit
  ([#5996](https://github.com/AlexanderNenninger/sverify/issues/5996)). A query on Polars with
  `percent_rank` or `cume_dist` is touched too: over a single partition their last digit could be
  off, so that a filter such as `p <= 0.7` lost or kept a row wrongly
  ([#6039](https://github.com/AlexanderNenninger/sverify/issues/6039)). On DuckDB and Spark such a
  node resumes. If Polars stored the table and you now refresh it on another engine, write to a new
  sink: a refresh of the old one can stop with `changes delete rows that are not in the inputs`.
- A query that groups, uses `DISTINCT` or a semi or anti join, and multiplies two decimals
  that both have decimal places, as in `sum(price * rate)`, or takes a remainder of such a
  product or of a constant
  ([#5678](https://github.com/AlexanderNenninger/sverify/issues/5678)). It doesn't count in a
  filter, in an Ibis `count`, in an Ibis `mean` without a remainder, above the group, or under a
  cast to more decimal places than either factor has, and neither does a query with one
  aggregate over another. SQL nodes are touched too, though their rows were right. A node that
  reads such a table resumes, and gets the corrected rows once the table has them.
- A query with a `SUM` and a `DOUBLE` constant that may be what a column holds, as in
  `SELECT sum(z) FROM (SELECT CAST(3.5 AS DOUBLE) AS z FROM t)`
  ([#6056](https://github.com/AlexanderNenninger/sverify/issues/6056)). A constant that is only an operand doesn't count, as in
  `sum(x * 0.5)`, nor does one beside a `DOUBLE` column, as in `sum(coalesce(x, 0.0))`. On DuckDB
  and Spark such a node stored the sum as an integer, 10 for 10.5; its column is `DOUBLE` after the
  refresh, also where the integer was right.

To see whether a refresh rounded a table (#5678), look at the decimal places of the column:
`sum(price * rate)` of two columns with two places has four, and a rounded sum ends in `00`,
as 0.3900 does for 0.3885. One such value can be right; a column where most groups
that a refresh changed end so isn't. To be sure, run the query on the source and compare.

A condition that sets rows aside (`on_violation="quarantine"`) is touched in the
same cases, and its node is computed again too.

Some touched nodes can't be computed again without a risk to rows that only the
table holds, and the refresh stops with a `SinkKept` error before it writes:

- a node whose time buckets are final (`arrives_within`);
- a node over a source that may forget rows, such as `from_query`, if a stored row
  isn't in the new result. A corrected row looks the same as a lost one, so this
  stops also where the source still has every row. A query on Polars that divides
  doubles or calls `percent_rank` or `cume_dist` (#5996) can stop here once, also if its
  source only ever adds rows and the node would have gone on without a stop.

Write such a node to a new sink, and keep the old table until you have compared the
two.

A table that 0.12.1 wrote from the start has the right rows for the `float32` queries (#5538).
It may hold wrong rows, as one that 0.12.0 wrote may, for the integer queries (#5543) if
Polars wrote it, and for those with a `NULL` (#5504) if DuckDB or Spark did. Its record looks
like that of a table that 0.12.0 began, so it is treated the same in each case: its node is
computed again once, or stops in the two cases above and needs a new sink.

If 0.12.2 has already refreshed a node, this release resumes it, except for the queries on Polars
that divide or use `percent_rank` or `cume_dist` (#5996), and where `started` says `the plan
changed`: a constant beside an untyped `NULL`, as in `CASE WHEN a = 1 THEN NULL ELSE '007' END` next to a subquery, a `nullif` such as
`t.a.nullif(ibis.null("float64"))` over an integer column, and the division, `NOT IN` and `IN`
queries above.
Such a node is computed again, or stops in the two cases above. Its rows stay the same, but for
the digits and rows that #5996 corrects.
