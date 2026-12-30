### A final day stays final when its buckets become hours

The sink's record named the start of the last final bucket, but not its end. If you made the buckets narrower under the
same column name, such as a day into hours, a final day opened again. A row that the source had deleted from it, and
that the job hadn't read yet, left the sink without an error, if you also widened `arrives_within`, or removed it then
or earlier ([#6679](https://github.com/AlexanderNenninger/sverify/issues/6679)). The record now also says where the
final time ends, and it stays final whatever the buckets are:

- With narrower buckets the node goes on, and a deleted row of the final time counts as expired. Without
  `arrives_within`, the deletion stops the refresh with `SinkKept`.
- If one of the new buckets would be final in part, such as a day of which only the first hours are final, the refresh
  stops with `SinkKept`.
- If sverify 0.13 or earlier wrote the sink and a bucket is final, a changed query stops with `SinkKept` until you have
  refreshed the unchanged node once.

sverify doesn't look for rows that left a sink under an earlier release.
