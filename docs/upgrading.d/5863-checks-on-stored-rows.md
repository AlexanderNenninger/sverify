A node over a source with [`arrives_within`](how-to-time-buckets.md) that checks
`sv.rows_per`, `sv.non_overlapping` or `sv.references` with
`on_unproved="check"` now keeps every time bucket, since the check needs the
stored rows. If an earlier release dropped the final buckets of such a node, each
refresh stops with a `SinkKept` error, "holds final buckets of …", and writes
nothing. Write the node to a new sink, and keep the old table until you have
compared them: it may hold buckets whose rows the source no longer has.
