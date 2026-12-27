### Delta tables with deletion vectors read again on deltalake 1.7.0

With deltalake 1.7.0, sverify couldn't read some Delta tables in which only some files have a deletion vector, as after a `DELETE` by Spark or Databricks on one of several files: a `DeltaSource` over it stopped with a `TypeError` ([#5528](https://github.com/AlexanderNenninger/sverify/issues/5528)). It now reads such a table on 1.6.6 and 1.7.0.
