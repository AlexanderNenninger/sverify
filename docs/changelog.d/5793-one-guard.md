### A recompute no longer replaces rows that only the sink still has

A restarted job sometimes has to compute a node again. If the node also read a source that had purged old rows, such as a query over the last 30 days, their results could be lost from the sink. The refresh now raises `SinkKept` and writes nothing if a stored row isn't in the new result ([#5793](https://github.com/AlexanderNenninger/sverify/issues/5793)). One rule holds for every cause.

The rule applies to a node that reads a source whose old rows can go without sverify seeing a delete: a `from_query` query with a cursor, `from_files`, or a `Source` of your own with `restore`. Delta and Iceberg tables and tables in memory aren't such sources, and a node over those alone is computed again as before. If its sink holds final time buckets, the count of expired rows in the sink's record still decides: the refresh stops if the source has expired some of their rows, or if the count isn't known.

If you change the query of a node over a source that can lose rows this way, you usually need a new sink: a changed measure or a new column changes the stored rows, and sverify can't tell that from rows the source lost. The message names the two ways on: write the node to a new sink, or move the old table away and refresh again.

The refresh now stops in these cases, where it replaced the rows before:

- you changed the node: its query, its conditions, its `semantics` or a table in memory that it reads. This used to replace the rows with a warning
- 0.11 or an earlier release wrote the sink, and you removed the node's `arrives_within` and added, removed or renamed a column at once. This used to replace the sink without a word, and with it the final time buckets that only the sink had
- a table that the node reads was dropped and created again, or restored to an earlier version
- the recorded version of such a table was vacuumed. A union could lose rows here without a message ([#6197](https://github.com/AlexanderNenninger/sverify/issues/6197)), and now it also stops if a row of the table was updated, though no row was lost. Keep the table's old versions for longer than the job ever goes without a refresh to avoid that
- the source's `restore` no longer has the recorded cursor
- a file that `from_files` had read was removed, and the refresh needs its rows. Otherwise the node goes on from its stored rows ([#5612](https://github.com/AlexanderNenninger/sverify/issues/5612))
- the Delta or Iceberg table of the sink has rows and no longer has sverify's record
- a condition that sets rows aside is a Python function, which sverify can't recognise after a restart

A running job stops in two more cases:

- Another writer added or changed a row in a final time bucket of the sink. The next refresh used to record it as sverify's own ([#5759](https://github.com/AlexanderNenninger/sverify/issues/5759)). If rows were only deleted there, as when you delete a person's rows for good, the refresh still goes on, and now warns how many are gone. A change to an open bucket is still repaired.
- A source table was dropped and created again, and the sink holds final time buckets. The refresh used to keep the old table's buckets beside rows of the new one ([#5917](https://github.com/AlexanderNenninger/sverify/issues/5917)). A restarted job already stopped here.

A sink that can't be read back, for a node over such a source, now warns at each restart that computes it again.
