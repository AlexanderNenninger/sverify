### Two jobs over a source table that is created again

If two jobs refreshed the same node while its source table was dropped and created again, the
job that had read the old table could write last
([#6550](https://github.com/AlexanderNenninger/sverify/issues/6550)). The sink then held the
old table's rows, or, in a `DeltaSink` with time buckets, rows of both tables, with no warning.
Often only a restart put that right, and where that job's batch had made a time bucket final,
the node needed a new sink. 0.12.2 and 0.13.0 did this.

Now a job reads the source's id again before it replaces rows of another table. If the table
it read is gone, it writes nothing, reads the new one and tries once more. If that fails too,
the refresh raises `ConcurrentWriteError`.
