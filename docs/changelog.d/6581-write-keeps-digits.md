### A merge into a narrower column

A `DeltaSink` and an `IcebergSink` merge into a table without changing its column types. If a column was narrower
than the node's values, such as `DECIMAL(9, 2)` for 1.2345, a Delta table could store a rounded value, and an Iceberg
table could get a file that no reader opens
([#6581](https://github.com/AlexanderNenninger/sverify/issues/6581)). A value that doesn't fit now stops the refresh
with `ResumeRefused` before anything is written, also inside a list, a struct or a map. If every value fits, the
merge goes on with the table's types. No way to a wrong value or file is known with a released version: the check
guards against a later release of sverify or of an engine that types a column differently.
