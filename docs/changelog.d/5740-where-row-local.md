### A source's `where` must be a fact about the row

`DeltaSource` and `IcebergSource` refuse, where they are built, a `where` that reads the clock or the connection (`now()`, `current_date`), a random value, a window, an aggregate or a subquery; that calls a function DuckDB does not list, or a DuckDB macro that reads any of these (`ago`, `geomean`); or that has text after the condition (`LIMIT`, `QUALIFY`, a second statement). A source tests each change by itself, once, when it arrives, so a row that `ts <= now()` held back was never tested again, and a proved node went on without it. Put the condition in the node's query, which is computed on every refresh ([#5740](https://github.com/AlexanderNenninger/sverify/issues/5740)).

An engine plugin's `Store` has an optional method `where_refusal`, asked only of DuckDB's store, which says why a source's `where` is not a fact about the row. Its default refuses every `where`, so leave it out. `assert_store` checks it.
