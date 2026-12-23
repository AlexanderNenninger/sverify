### An outside change of a sink no longer costs it its final time buckets

If another writer changes rows of a `DeltaSink`, for example with an `UPDATE`, a `DELETE` or a
`RESTORE`, a restarted job can't resume from it. It replaced the sink from the current source
then, and lost final buckets whose rows the source had expired. It now raises a `ValueError` and
writes nothing if the sink's last record names final buckets, or if a release before 0.12 wrote
it and the node has an `arrives_within`. The table stays as the other writer left it. Write the
node to a new sink, and keep the old table for its final buckets. The new sink starts from what
the source holds, so delete rows from the source too if they must go for good. `OPTIMIZE` and
changes of table properties don't stop a job
([#4595](https://github.com/AlexanderNenninger/sverify/issues/4595)).
