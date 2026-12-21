### A refresh's report keeps what it did, and keeps the data out of its errors

These changes are part of [#4323](https://github.com/AlexanderNenninger/sverify/issues/4323):

- `sverify refresh --format json` lists the nodes a failed refresh had
  already written, which stay written.
- Each node's entry lists the credentials its stage used (`credentials`).
- Without `--examples`, an error raised outside sverify, such as a source's
  own, shows only its type, because its message may quote your data.
- The pipelines template's refresh fails when its preliminary check fails,
  and the alert names the check.
- The hint for an operation inside an AND or OR says why the guard doesn't
  protect it under the semantics in use.
- A Delta or Iceberg sink with `compact_every` counts its writes across
  processes: the count is kept in the sink's record (`Contract.writes`), so a
  job that runs once a day still compacts every `compact_every` writes.
