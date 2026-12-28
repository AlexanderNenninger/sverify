### A failed write no longer takes another job's commit for its own

With two jobs on one sink, a job whose write failed could store a group twice at its next
batches, under a proved verdict, or stop with a `DeltaError` where the columns are `NOT NULL`
([#5896](https://github.com/AlexanderNenninger/sverify/issues/5896)). It needed a node
with a `min` or `max` beside a sum of doubles, and the other job to commit the same source
versions first, with sums that it had added in another order.
The first job then deleted the rows that it remembered, which weren't the stored ones. Now it
goes on from the rows in the sink. A sum or mean alone was right in our
runs.

In 0.12.1 and 0.12.2 this happens with `DeltaSink`, also where both jobs run on Polars. With both on DuckDB
it didn't show in our runs. This release doesn't repair a sink that already holds a group twice,
and a restart keeps both rows. To check one, count the rows per group key in the sink. If a key
has more than one row, write the node to a new sink. The new sink lacks what the source no longer
has, so keep the old table: it may hold the only copy of those groups.
