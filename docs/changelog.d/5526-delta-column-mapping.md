### A refresh no longer breaks a Delta table with column mapping

If another tool had switched on column mapping for a stored node's local Delta table, a refresh that replaced the table's rows left it unreadable, for sverify and for deltalake. That was new in 0.12.0 ([#5526](https://github.com/AlexanderNenninger/sverify/issues/5526)). The refresh now stops with a `DeltaError` and leaves the table as it was, as 0.11.0 did. Write a changed node to a new table there. If 0.12.0 broke a table, no rows are lost: stop everything that writes it, and move the last file of its `_delta_log` folder away.
