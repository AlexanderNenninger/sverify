### A row deleted from a final time bucket is counted once

A node whose source has two `arrives_within` on one time column, such as one hour and two hours, counted each row that
the source deleted from a final bucket twice in its sink's record. It now counts the row once. The rows in the sink were
right ([#5872](https://github.com/AlexanderNenninger/sverify/issues/5872)).

The report of a node without time buckets no longer says that an old row was deleted from a final bucket: such a node has
none, and the row leaves its sink.
