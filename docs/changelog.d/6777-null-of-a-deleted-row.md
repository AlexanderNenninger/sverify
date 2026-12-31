### An Iceberg sink goes on after a rule gets stricter

After a rule ruled out NULL in a column, every refresh that deleted a row stopped with `Casting field 'x' with null values
to non-nullable`, if a row deleted before had a NULL there: Iceberg keeps such a row in its data file. This was on Polars
and Spark, and nothing wrong was written ([#6777](https://github.com/AlexanderNenninger/sverify/issues/6777)). The sink
now compares only the rows that are still there. A stopped sink goes on at the next refresh.
