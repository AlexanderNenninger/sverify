### Some stored tables are computed again

Three fixes change the result of a query that 0.12.0 may have stored wrongly. The first
refresh with this release computes such a node again, and `started` in the refresh's
report says `sverify changed what this plan computes`, with the issue. Every other
node resumes as before. These queries are touched, on every engine, also where the
engine computed them right:

- A query that reads a `float32` anywhere and casts a column or an expression to
  `float64` ([#5538](https://github.com/AlexanderNenninger/sverify/issues/5538)).

A condition that sets rows aside (`on_violation="quarantine"`) is touched in the
same cases, and its node is computed again too.

Some touched nodes can't be computed again without a risk to rows that only the
table holds, and the refresh stops with a `SinkKept` error before it writes:

- a node whose time buckets are final (`arrives_within`);
- a node over a source that may forget rows, such as `from_query`, if a stored row
  isn't in the new result. A corrected row looks the same as a lost one, so this
  stops also where the source still has every row.

Write such a node to a new sink, and keep the old table until you have compared the
two. That also holds for a table that 0.12.1 wrote from the start: its rows are
right, but its record doesn't tell it from one that 0.12.0 began.
