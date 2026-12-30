### A final time bucket stays in the sink when you change `arrives_within`

With `on_violation="quarantine"` or `"hold"`, a changed `arrives_within` has the node computed again. If the bound was
wider than before or removed, and the source had deleted rows of a final bucket that the job hadn't read yet, the
bucket left the sink without an error ([#6666](https://github.com/AlexanderNenninger/sverify/issues/6666)). Now a
node that is computed again takes over from the sink's record which buckets are final, as a resumed one does:

- With a wider or narrower bound, those buckets stay, and rows that the source deletes from them count as expired.
- Without `arrives_within`, a refresh that would change such a bucket stops with `SinkKept`.
- If you rename or drop the bucket column, the refresh now stops with `SinkKept` once a bucket is final, also without
  `arrives_within`. The record can't tell a new name from other buckets, and without the column sverify can't tell
  which rows are final.

sverify doesn't look for buckets that left a sink under an earlier release.
