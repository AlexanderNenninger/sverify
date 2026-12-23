### Spark SQL: `RANGE` frames with an offset over an integer key

`verify` reads a window frame such as `RANGE BETWEEN 1 PRECEDING AND CURRENT ROW` in Spark SQL where the window orders by one integer column. A bound that leaves the column's type is an overflow, which a bound on the column in `requires` rules out; Spark raises on it too, except where no row is left to compare with it ([#4637](https://github.com/AlexanderNenninger/sverify/issues/4637)).
