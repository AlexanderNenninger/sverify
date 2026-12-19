### Polars sums a narrow integer VALUES column

`SUM` over a `VALUES` column of `SMALLINT` or `TINYINT` raised "unsupported
cast from Int16 to DECIMAL(38, 0)" on Polars. The integers widen to 64 bits
before the cast
([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359), U31).
