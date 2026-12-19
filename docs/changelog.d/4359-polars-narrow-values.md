### Polars sums a narrow integer VALUES column

`SUM` over a `VALUES` column of `SMALLINT` or `TINYINT` raised "unsupported
aggregate sum of Int16" on Polars. The integers widen to 64 bits
before the aggregate or a DECIMAL cast
([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359), U31).
