### SQL lift: a RANGE offset past the key's type widens as in DuckDB

A window's `RANGE` frame with an integer offset that the `ORDER BY` key's type can't hold no longer raises on every row. DuckDB computes such a bound in the offset's own type (INTEGER, BIGINT or HUGEINT), and the lifted plan now raises only on the rows where DuckDB raises ([#4351](https://github.com/AlexanderNenninger/sverify/issues/4351)). A dialect whose engine casts the offset to the key's type, as Spark does, refuses such an offset.
