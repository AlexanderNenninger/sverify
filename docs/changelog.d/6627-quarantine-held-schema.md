### A quarantine over nested columns on DuckDB

On DuckDB, a node with `on_violation="quarantine"` could stop with a `SchemaError` once its source changed, although
the source's schema hadn't ([#6627](https://github.com/AlexanderNenninger/sverify/issues/6627)). It did so over a
struct with a NOT NULL field, and over Iceberg also over a list column or a struct with text. Such a node now goes on.
If a NOT NULL column of its source gets a NULL, the node stops with the `SchemaError` that says so, not with a
`ValueError`. No release stored wrong rows here.

Also, a refresh no longer stops if a column was added to a source that has a NULL struct with a NOT NULL field.
