### Sverify knows from the record's release whether a sink may hold dropped buckets

- A sink that 0.11 or earlier wrote doesn't say whether the source had already deleted rows of its
  final buckets, so a node with an `arrives_within` stops before it replaces such a sink. If the
  node keeps every bucket today, its next change recorded that no row was deleted, and a later
  recompute replaced the sink. The record now stays unknown, and the recompute stops with
  `SinkKept`.
- A node that 0.12 or later stored without an `arrives_within` never dropped a bucket. If you added
  one and changed the query, the refresh stopped with `SinkKept` for no reason. Now it computes the
  node again.

([#6223](https://github.com/AlexanderNenninger/sverify/issues/6223))
