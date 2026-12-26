A node over a source with [`arrives_within`](how-to-time-buckets.md) that checks
`sv.rows_per`, `sv.non_overlapping` or `sv.references` with
`on_unproved="check"` now keeps every time bucket, since the check needs the
stored rows. Such a node resumes from a table of an earlier release. If its
source then deletes the rows of a final bucket, or no longer has the version
that the table was computed from, the refresh stops with a `SinkKept` error and
writes nothing. Write the node to a new sink, and keep the old table until you
have compared them: it may hold buckets whose rows the source no longer has.
