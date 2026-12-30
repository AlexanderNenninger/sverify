### A NOT NULL column that no node reads

A running job could stop at its next refresh if its source had a `NOT NULL` column that the node doesn't read
([#5891](https://github.com/AlexanderNenninger/sverify/issues/5891)). On Polars and Spark, it did so if the node
filtered or the source had a `where`, with `Casting field … with null values to non-nullable`. After a column was added
to the source, DuckDB stopped too. Such a job now goes on. A `NULL` that the source really has in a `NOT NULL` column
is still refused, also where no node reads the column. On Spark, a delete from a source with a map column that no node
reads works too. No release stored wrong rows here.
