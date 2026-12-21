### Spark: columns of two tables that differ only in case

The Spark SQL lift refused every query over inputs that had, say, `k` in one table and `K` in another. It now reads a column qualified with the table that has it, in that table's case, and refuses only a reference that could name either ([#4599](https://github.com/AlexanderNenninger/sverify/issues/4599)).
