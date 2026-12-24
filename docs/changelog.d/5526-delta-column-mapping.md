### A refresh no longer breaks a Delta table with column mapping

0.12.0 can leave a local Delta table that nothing can open, neither sverify nor deltalake, if another tool has switched on column mapping for it ([#5526](https://github.com/AlexanderNenninger/sverify/issues/5526)). It happens when a refresh replaces the table's rows: after a change of the node's query, also one that keeps the columns, and with an unchanged query if sverify doesn't know the operation that switched the mapping on. The refresh now stops with a `DeltaError` and leaves the table as it was, as 0.11.0 did. The cases were tested with mappings made by hand, not by Databricks or Spark.

- If the refresh is refused, write the node to a new table. Deltalake can't replace the rows of a table with column mapping.
- If 0.12.0 already broke a table, no rows are lost. Stop everything that writes it, and move the last file of its `_delta_log` folder away. The table opens again.
