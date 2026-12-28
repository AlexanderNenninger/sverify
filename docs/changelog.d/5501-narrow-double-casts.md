### A double cast to a narrow integer is checked against the type's range

A cast of a double to `INTEGER`, `SMALLINT` or `TINYINT` was `proved` wherever the value fits a `BIGINT`. `CAST(floor(x) AS SMALLINT)` with `x` between 0 and 1000000 had no error, and DuckDB stops at the first value above 32767 ([#5501](https://github.com/AlexanderNenninger/sverify/issues/5501)). Where such a cast stood in a filter or below an aggregate, sverify gave rows and DuckDB raises.

- The cast is now an error of kind "cast out of range" unless a bound keeps the value in the type's range, under both semantics, in SQL, in a Substrait plan and for the elements of a list. Ibis's casts had this check already.
- The hint names the type's range and what to write, for a double, an integer and a decimal alike. For `SMALLINT` and `TINYINT` it now names a bound on the column where one proves the cast; before, it said that sverify found none.
- [Upgrading](upgrading.md#casts-of-doubles-to-integer-and-narrower) lists what to change.
