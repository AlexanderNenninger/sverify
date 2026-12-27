### A sink's old record stays a reason to stop after the next write

A sink that a release before 0.12 wrote doesn't say whether the source had already deleted rows
of its final buckets, so a node with an `arrives_within` stops before it replaces such a sink. If
the node keeps every bucket today, its next change recorded that no row was deleted, and a later
recompute replaced the sink. The record now stays unknown, and the recompute stops with `SinkKept`
([#6223](https://github.com/AlexanderNenninger/sverify/issues/6223)).
