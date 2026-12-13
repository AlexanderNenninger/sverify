### A double sum that overflows beside an infinity raises

A double `SUM`, `AVG` or window sum whose finite values overflow before an
infinity is added gave NaN on DuckDB and Polars, where the reference gives the
infinity. The run now raises "overflow to infinity" there, as it does for
finite values that overflow
([#3802](https://github.com/AlexanderNenninger/sverify/issues/3802),
[DuckDB](../engines/duckdb/facts/duckdb-sum-partial-overflow.json),
[Polars](../engines/polars/facts/polars-sum-partial-overflow.json)).
