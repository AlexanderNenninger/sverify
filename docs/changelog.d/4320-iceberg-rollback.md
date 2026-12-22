### Incremental refreshes: Iceberg rollbacks

- A sink whose Iceberg source was rolled back is rewritten with the rows at the source's current version, where it kept the rows of the version the source gave up.
- A sink's write says why it replaced the table's rows, in `SinkWrite.cause` and in the refresh's JSON.
- An Iceberg source refuses to go back to a version before the one its reader holds, where the table still has that one; the change would have kept the newer rows.
- A rolled-back Iceberg sink reads the contract of the write its current snapshot holds, not the later write's.
- A replacement of an Iceberg sink's rows records the write on its append only, so the empty table between, rolled back to, is no write.

Part of [#4320](https://github.com/AlexanderNenninger/sverify/issues/4320).
