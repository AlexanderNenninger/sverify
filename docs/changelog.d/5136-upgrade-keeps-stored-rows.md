### An upgrade no longer drops rows that only a sink holds

The first refresh after an upgrade computes stored nodes again. Two kinds of
sinks lost rows by it, without a word. Now the refresh raises a `ValueError`,
the sink keeps its rows, and the message says what to do: write the node to a
new sink and keep the old one as the record, or stay on the earlier version.

- A node over a source with `arrives_within`, on a `DeltaSink` or your own sink
  with `keeps_retired = True` that sverify 0.11 or earlier wrote. Such a sink
  may hold final buckets whose rows the source has deleted. Most of these nodes
  resume instead (#4303)
  ([#5136](https://github.com/AlexanderNenninger/sverify/issues/5136)).
- A node over `from_query`, `from_files` or a source of your own with
  `restore`, where the sink holds a row that the view computed again lacks
  ([#5137](https://github.com/AlexanderNenninger/sverify/issues/5137)). Where
  nothing is missing, the sink is written again as before.

`from_query` reads the cursors that 0.11 recorded, where it read the whole
table again. The reason "the plan changed" says where the query may be the
same and sverify reads it in another way since the release that wrote the
sink.

After a change of a node's own plan, over such a source, the refresh report
says that the sink was rebuilt from what the source returns now, with its rows
before and after.
