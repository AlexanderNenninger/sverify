### A type declared as `DECIMAL(5)` has scale 0

`DECIMAL(5)` and `NUMERIC(5)` in `tables=`, a schema file, an ODCS contract or an OpenLineage event were read as `DECIMAL(5,3)`, so `amount < 100` was proved of a column that holds 12345. They are read as `DECIMAL(5,0)`, as DuckDB reads them, and so is a cast to a list of them ([#5650](https://github.com/AlexanderNenninger/sverify/issues/5650)).
