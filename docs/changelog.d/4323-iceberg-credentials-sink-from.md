### Iceberg credentials, `sink_from` and the pipelines template's exports

- A refresh that rereads the files of an unchanged Iceberg input in S3 uses the
  credentials of the table's latest load, not the ones the catalog gave when
  the files were first listed, which may have expired.
- `sink_from` doesn't call your function when an input changes but no row of
  the node's table does, such as a change the node filters out. The write
  reads `update`, with 0 rows written.
- The pipelines template no longer writes a Substrait plan whose verdict
  differs when read back. The check still fails.

Part of [#4323](https://github.com/AlexanderNenninger/sverify/issues/4323).
