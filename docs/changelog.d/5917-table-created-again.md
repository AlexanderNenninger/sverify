### A running job goes on where its source table was created again

If the source table of a node with `arrives_within` was dropped and created again while a
job ran, and the new table had rows older than the job's watermark, every refresh stopped
with a `PreconditionError` until you restarted the job
([#5917](https://github.com/AlexanderNenninger/sverify/issues/5917)). The watermark now
starts anew from the new table's rows, as after a restart, and the report says so. The job
then rewrites the sink from the new table where the sink holds no final time bucket: an
`IcebergSink`, and a `DeltaSink` before its first bucket is final.

A sink that holds final buckets of the old table still stops the refresh with `SinkKept`,
and nothing is written. Write the node to a new sink, and keep the old one as the record.

If another job had already written the new table's rows to a `DeltaSink`, a job that had
still read the old table could add its rows beside them. The sink then held rows of both
tables, and often only a restart put that right. It now holds the rows of one table. The
job that read the old table can still write last
([#6550](https://github.com/AlexanderNenninger/sverify/issues/6550)).
