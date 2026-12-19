### A recompute keeps the bucket state bounded

A view with `arrives_within` and sums or counts keeps a state per group.
When a source served a whole snapshot, the view recomputed every group,
final buckets included, and kept them until the watermark next moved. The
recompute now drops the final buckets as the refresh does, and the retention
report's `rows` counts the state per group too
([#4424](https://github.com/AlexanderNenninger/sverify/issues/4424)).
