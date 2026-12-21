### Refreshes keep their state through more of what happens to a pipeline

- A view whose aggregate reads another relation through a scalar subquery is
  recomputed and diffed when that relation changes; touched groups left it
  stale ([#4322](https://github.com/AlexanderNenninger/sverify/issues/4322)).
- A process that reads a source that cannot restore never writes a sink at an
  epoch below another process's commit: it numbers its read above the record
  ([#4322](https://github.com/AlexanderNenninger/sverify/issues/4322)).
- A sink without a reader that skips its write because another writer is ahead
  no longer gives its own older rows to the nodes reading it; they raise
  until the process reaches that writer's state
  ([#4322](https://github.com/AlexanderNenninger/sverify/issues/4322)).
- After a first write whose acknowledgement was lost, the next refresh writes
  its change on that write rather than replacing the rows
  ([#4322](https://github.com/AlexanderNenninger/sverify/issues/4322)).
- A user column named as one of sverify's temporary columns
  (`__sverify_row`, `__sverify_old`, `__sverify_op`) no longer collides with
  it in DuckDB's weighted tables or Delta's Arrow merge; a semi or anti join
  whose side holds an unread struct column applies its changes; a watermark
  before the calendar's first day is none rather than an error after the
  sink's commit; and `arrives_within`'s bound on open buckets is counted in
  integers ([#4322](https://github.com/AlexanderNenninger/sverify/issues/4322)).
