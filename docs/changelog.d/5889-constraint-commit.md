### A Delta sink's CHECK commit no longer certifies another writer's rows

When a replace of a `DeltaSink` adds CHECK constraints, it commits the rows first and the constraints, with the sink's record, in a second commit. If another writer appended to the table between the two, the second commit landed on top of that append and recorded the replace's contract for a table that held the foreign rows too; only `refresh(audit=True)` after a restart found them ([#5889](https://github.com/AlexanderNenninger/sverify/issues/5889)). The second commit now stands on the version the replace wrote, is never retried, and fails with `ConcurrentWriteError` if anything was committed since. The next refresh computes the sink again.

A table that an earlier release stored this way holds the foreign rows. To check it, refresh with `refresh(audit=True)`.
