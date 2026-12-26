### An interrupted refresh no longer leaves a Delta table that can't be read

With `DeltaSink` on a local path, an interruption while the commit was being written, such as
Ctrl-C, could have sverify delete the files that this commit named
([#6026](https://github.com/AlexanderNenninger/sverify/issues/6026)). Reading the table then
raised `FileNotFoundError`, and so did every later refresh. It happened at a node's first write
and where all rows were replaced, not where a change was applied. 0.12.0 and 0.12.1 do this, on
every engine.

After an error, sverify now looks in the table's log first and keeps the files that a commit
names. The table has either the old rows or the new ones, and the next refresh goes on from them.

A table that is already unreadable can be recovered: with the `deltalake` package,
`table = DeltaTable(uri)` and `table.restore(table.version() - 1)` bring back the rows from before
the interrupted refresh, and the next refresh brings them up to date. After an interrupted first
write there are no older rows: move the table's directory away and refresh again.
