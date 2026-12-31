### A map column that no node reads, on Spark

On Spark, a delete from a source with a map column that no node reads no longer stops the refresh
([#5891](https://github.com/AlexanderNenninger/sverify/issues/5891)). Nothing wrong was stored.
