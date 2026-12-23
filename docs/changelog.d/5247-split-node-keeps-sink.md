### Splitting a node no longer drops final time buckets from its 0.11 sink

A sink that 0.11 wrote may hold rows that its source no longer has, such as final time
buckets. If you split its node in two and kept the sink for the last step, the first
refresh replaced the sink and lost them. It now raises a `ValueError` and writes nothing
if the sink holds a row that the new result lacks
([#5247](https://github.com/AlexanderNenninger/sverify/issues/5247)). Write the last node
to a new sink, and keep the old one as the record. Or move the old table away and refresh
again, and the node is written to the same place from its sources; delete the old table
only once you have compared the two, as its history goes with it. The same holds where a
source of the node was created again, or is at a lower version than 0.11 recorded: moved
to another folder, or rolled back. It applies to a `DeltaSink`, to a sink of your own
with `keeps_retired = True` that can be read back (`source()` and
`writes_atomically = True`), and to a node over `from_query` on any such sink or an
`IcebergSink`. Data that arrived since 0.11's last refresh can stop such a split too. The
messages that advise to split a node now say this.
