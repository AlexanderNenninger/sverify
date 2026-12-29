### A struct or map column named `s`, `t` or `z`

A struct or map column with one of these names, in upper or lower case, could be taken for a table
that sverify's own DuckDB statements call by that name
([#6604](https://github.com/AlexanderNenninger/sverify/issues/6604)):

- On DuckDB, with a column named `s`, a delete could remove nothing, with no error. The node then kept
  rows that its source had deleted, in `to_arrow()` until the process ended, and an aggregate's sink
  could keep the groups of deleted rows. The sink is affected where sverify holds a copy of the
  source's rows: a Delta table with column mapping, or another table whose files DuckDB
  doesn't read itself. If you have such a node, write it to a new sink.
- With a column named `t` or `z`, a refresh or `StaticSource.apply` stopped with "no such row", on
  every engine.

sverify now chooses names that no column of the table has.
