### A sink's commit no longer lands on another application's commit

`DeltaSink` and `IcebergSink` commit only on the table version `contract()`
read. delta-rs and pyiceberg retried a failed commit on top of a commit
another application made in between, so the sink recorded its contract over
rows it never checked, and an Iceberg downstream node trusted that contract.
The write now raises `ConcurrentWriteError`, and the next refresh replaces
the table ([#3687](https://github.com/AlexanderNenninger/sverify/issues/3687)).

A `DeltaSink` or `IcebergSink` change that deletes rows finds them in the
files of the version `contract()` read: another process's compaction in
between raised a bare `KeyError` from a `DeltaSink` and now raises
`ConcurrentWriteError` ([#3745](https://github.com/AlexanderNenninger/sverify/issues/3745)).
A `DeltaSink` batch that changes no row of the node commits its record anyway:
the table then holds the state's epoch, where the next refresh used to
overwrite the whole table ([#3756](https://github.com/AlexanderNenninger/sverify/issues/3756)).
