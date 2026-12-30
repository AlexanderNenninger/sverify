### Deletes over a table with a struct or map column named `s`, `t` or `z`

A struct or map column with one of these names, in upper or lower case, could be taken for a table
that sverify's own DuckDB statements call by that name
([#6604](https://github.com/AlexanderNenninger/sverify/issues/6604)). 0.13.1 has this bug too:

- On DuckDB, with a column named `s`, a delete in the source could remove nothing, with no error. The
  node's stored table then kept the deleted row, and its counts included it. This happened with a
  quarantine (`on_violation="quarantine"`), and over a table that DuckDB doesn't read itself, such as
  a Delta table with column mapping. Without either, a node that reads a map column kept the row only
  in `to_arrow()`, until the process ended.
- With a column named `t` or `z`, a refresh or `StaticSource.apply` stopped with "no such row", on
  every engine. Nothing wrong was stored, and the refresh works again.

sverify now chooses names that no column of the table has.

A stored table isn't computed again by the upgrade. If a node on DuckDB has such a column named `s`
and its source has had deletes, its table can hold deleted rows until a source of the node next
changes; the first refresh of the restarted job after that removes them. To have it right at once,
write the node to a new sink. Don't delete the old table: it can hold final time buckets that its
source no longer has, and its quarantine table can hold the only copy of a row.
