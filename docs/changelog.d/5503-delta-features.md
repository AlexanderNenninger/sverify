### A new timestamp column no longer breaks a Delta table

0.12.0 can leave a local Delta table that nothing can open, neither sverify nor deltalake ([#5503](https://github.com/AlexanderNenninger/sverify/issues/5503)). It happens when a node's changed query gives a table its first timestamp column without a time zone, its first one in nanoseconds, or its first map that holds such a timestamp. No rows are lost. To repair a table:

1. Upgrade to this release, and stop everything that writes the table.
2. Move the last file of the table's `_delta_log` folder away, the one whose `metaData` has the new column. Keep it until the table is right.
3. Refresh the node. The refresh writes the new column with the table feature it needs.

A refresh of such a table now stops with an error that names this repair.

If you repaired a table with deltalake's `add_feature`, as an earlier version of the issue said, you need no further step. 0.12.0 forgot a node's record after that call, computed the node again and lost the rows that its source no longer had ([#5513](https://github.com/AlexanderNenninger/sverify/issues/5513)). The node now goes on from its record.
