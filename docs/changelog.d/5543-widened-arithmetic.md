### Arithmetic widened by a cast to BIGINT runs at 64 bits

`max(a::BIGINT + b::BIGINT)` over `INTEGER`, `SMALLINT` or `TINYINT` columns was proved
and then checked against the columns' own width when it ran, and so was such a sum in a
`GROUP BY` key, in a window or in another aggregate
([#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). DuckDB and Spark
stopped with `CAST to a 32-bit integer out of range`, and Polars returned wrong values.
They now run at 64 bits. Ibis's `x + x` over such a sum is no longer refused as 32-bit
arithmetic.
