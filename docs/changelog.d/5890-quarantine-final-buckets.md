### Quarantine and final time buckets

A node with `arrives_within` and `on_violation="quarantine"` had two faults with a repeated key
whose first row was in a final time bucket
([#5890](https://github.com/AlexanderNenninger/sverify/issues/5890)):

- The report and the sink's record counted that row as expired, though the source still had it. A
  later change of the plan was then refused without need. The report now says that the row was
  published and that its final bucket keeps it (`retracted_final`), and the record counts it as
  `set_aside`.
- If you deleted one of the two rows upstream, the other one was called late, and the node was held
  for good. The row is now released (`released_final`), and the final bucket stays as it is.

A row that the source deletes from a final bucket while it is in quarantine now counts as expired.

The record's count of expired rows was also too high after a held batch: each retry in the same job
added its rows again. They are now counted once, when the batch is applied.
