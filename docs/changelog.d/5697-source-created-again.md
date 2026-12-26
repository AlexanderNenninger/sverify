### A node over a source object notices a Delta or Iceberg table that was dropped and created again

A node restarted over the same `DeltaSource` or `IcebergSource` object that read the old table now computes again from the new one. Before, the object's cache of table ids answered, so a node that kept running while its source table was dropped and created again kept the rows of the old table, and its sink kept them after a restart.

Two nodes that read one source object, which is created again while they run, both read the new table now: the first node to read it no longer hides it from the second ([#5729](https://github.com/AlexanderNenninger/sverify/issues/5729)).

sverify can't find a sink that was stored that way: a refresh after the recreation, in the same process, recorded the new table's id beside the old rows. To check one, restart the job and call `refresh(audit=True)`: it raises `AuditError` and writes nothing if the sink holds rows of the old table, and passes if it doesn't. To compute one again, write the node to a new sink, and keep the old table until you've compared them ([#5711](https://github.com/AlexanderNenninger/sverify/issues/5711)).
