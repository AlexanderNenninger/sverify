### A node over a source object notices a Delta or Iceberg table that was dropped and created again

A new node built over the same `DeltaSource` or `IcebergSource` object as an earlier one, whose table was dropped and created again meanwhile, now computes again from the new table. Before, the object's cache of table ids answered, so the new node resumed the old table's rows, and its sink kept them after a restart. A single node that kept running was right.

Two nodes that read one source object, which is created again while they run, both read the new table now: the first node to read it no longer hides it from the second ([#5729](https://github.com/AlexanderNenninger/sverify/issues/5729)).

sverify can't find a sink that was stored that way: a refresh after the recreation, in the same process, recorded the new table's id beside the old rows. To check one, restart the job and call `refresh(audit=True)`: it raises `AuditError` and writes nothing if the sink holds rows of the old table, and passes if it doesn't. To compute one again, write the node to a new sink, and keep the old table until you've compared them ([#5711](https://github.com/AlexanderNenninger/sverify/issues/5711)).
