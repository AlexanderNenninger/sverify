### Column-mapped Delta tables with deltalake 1.8.0

A `DeltaSink` refuses to replace the rows of a table for which another tool has switched on column mapping. The check was
delta-rs's own until deltalake 1.8.0, which replaces them. A refresh on DuckDB then stored `NULL` in a renamed or added column
of such a table ([#6906](https://github.com/AlexanderNenninger/sverify/issues/6906)). sverify now checks this itself, also
for a quarantine table, and leaves the files of a mapped table to delta-rs on every engine, so that they carry the
mapping's names and field ids.

A change that breaks a constraint of a Delta table is now refused with a `PostconditionError` before anything is committed,
also where delta-rs writes the rows. Before, that was delta-rs's error, with the row's values in it.
