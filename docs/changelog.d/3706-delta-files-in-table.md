### A Delta log can no longer point the native scan outside its table

The native scan of a `DeltaSource` read every file the table's log named,
also one outside the table's directory (`../other/part.parquet`, an absolute
path) or, for a table in an object store, in another bucket or on the local
disk (`file:///…`). Whoever could write a table's log could make a reader read
that reader's own files. The scan now reads only files under the table's
directory or in its bucket, and otherwise falls back to delta-rs's read
([#3706](https://github.com/AlexanderNenninger/sverify/issues/3706)).
