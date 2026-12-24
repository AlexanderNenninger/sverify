### Delta tables with deletion vectors read again on deltalake 1.7.0

With deltalake 1.7.0, sverify couldn't read a Delta table in which only some files have a deletion vector, the usual state after a `DELETE` or `MERGE` by Spark or Databricks: a `DeltaSource` over it stopped with a `TypeError` ([#5528](https://github.com/AlexanderNenninger/sverify/issues/5528)). It now reads such a table on 1.6.6 and 1.7.0.
