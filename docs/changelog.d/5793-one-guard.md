### A recompute no longer replaces rows that only the sink still has

A restarted job sometimes has to compute a node again. If the node also read a source that had purged old rows, such as a query over the last 30 days, their results could be lost from the sink. The refresh now raises `SinkKept` and writes nothing if a stored row isn't in the new result ([#5793](https://github.com/AlexanderNenninger/sverify/issues/5793)). One rule holds for every cause.

The rule applies to a node that reads a source whose old rows can go without sverify seeing a delete: a `from_query` query with a cursor, `from_files`, or a `Source` of your own with `restore`. It also applies to a sink that may hold final time buckets. Delta and Iceberg tables, a `FlightSource`, and tables in memory aren't such sources, and a node over those alone is computed again as before.

If you change the query of a node over such a source, you usually need a new sink: a changed measure or a new column changes the stored rows, and sverify can't tell that from rows the source lost. The message names the two ways on: write the node to a new sink, or move the old table away and refresh again.

The refresh now stops in these cases, where it replaced the rows before:

- you changed the node: its query, its conditions, its `semantics` or a table in memory beside the source. This used to replace the rows with a warning
- a table that the node reads was dropped and created again, or restored to an earlier version
- the recorded version of such a table was vacuumed
- the source's `restore` no longer has the recorded cursor, or a file that `from_files` had read was deleted
- the Delta or Iceberg table of the sink has rows and no longer has sverify's record
- a condition that sets rows aside is a Python function, which sverify can't recognise after a restart

A running job stops in three more cases:

- Another writer changed a final time bucket in the sink. The next refresh used to record the changed bucket as sverify's own ([#5759](https://github.com/AlexanderNenninger/sverify/issues/5759)). A change to an open bucket is still repaired.
- Another job wrote the sink from later versions of some sources, and a source may have purged rows. The refresh raises `ConcurrentWriteError`, and the next one reads the later versions ([#5867](https://github.com/AlexanderNenninger/sverify/issues/5867)).
- A source table was dropped and created again, and the sink holds final time buckets. The refresh used to keep the old table's buckets beside rows of the new one ([#5917](https://github.com/AlexanderNenninger/sverify/issues/5917)). A restarted job already stopped here.

A sink that can't be read back now warns at each restart.
