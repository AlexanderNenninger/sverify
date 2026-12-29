### SQL text that names a field of a struct column `t`

sverify runs your SQL conditions over a table that it calls `t`. If the table has a struct or map column `t`
too, DuckDB and sverify took `t.id` for the table's column `id` and not for the struct's field
([#6612](https://github.com/AlexanderNenninger/sverify/issues/6612)). 0.13.0 and earlier releases have this
fault:

- **`where` of a `DeltaSource` or `IcebergSource`:** `where="t.id = 1"` could keep the wrong rows, in a change or
  in the first load. A sink could lack rows, or keep rows that the source had deleted. `t.id` is now the field
  everywhere. The same goes for the variable `t` of a lambda or a list comprehension, as in
  `len(list_filter(xs, lambda t: t.id > 3)) > 0`, which was misread without a column `t` too. A node over a source
  with such a `where` is computed again once. If its sink holds final buckets
  whose rows the source has deleted, the refresh stops with `SinkKept`.
- **Conditions in `requires` and `ensures`:** `t.id > 0` was checked and proved on the table's `id`, so data with a
  negative `t.id` passed. A name such as `t.id` or `s.id` is now refused if the table has a struct or map column of
  its first part, since sverify can't read a field in a condition yet. For the table's column, write `id`.

A `where` that means the table by `t.`, without such a column, stopped with DuckDB's error at the first load of a
Delta table. It is now refused with a message that says to write the column alone.

A sink's check that its node is the recorded one is also faster: 12 ms instead of 512 ms for a plan of 54 kB.
