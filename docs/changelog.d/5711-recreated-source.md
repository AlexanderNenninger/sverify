### Known issue: a second node can keep the rows of a source table that was recreated

If you drop a Delta or Iceberg source table and create it again, a second node that is built on the same
source object (`DeltaSource`, `IcebergSource`) and writes to the same sink can keep the old table's rows
([#5711](https://github.com/AlexanderNenninger/sverify/issues/5711)). It happens where the new table is at
the version that the sink was written from. Refreshing the same node again is right.

After you recreate a source table, start the job again or create a new source object. If the sink already
has the old rows, starting the job again isn't enough: delete the rows of the sink's table first.
