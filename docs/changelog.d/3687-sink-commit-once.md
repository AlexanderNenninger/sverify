### A sink's commit no longer lands on another application's commit

`DeltaSink` and `IcebergSink` commit only on the table version `contract()`
read. delta-rs and pyiceberg retried a failed commit on top of a commit
another application made in between, so the sink recorded its contract over
rows it never checked, and an Iceberg downstream node trusted that contract.
The write now raises `ConcurrentWriteError`, and the next refresh replaces
the table ([#3687](https://github.com/AlexanderNenninger/sverify/issues/3687)).
