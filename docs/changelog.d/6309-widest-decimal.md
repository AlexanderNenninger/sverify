### The mean of greatest() over two decimal columns runs on DuckDB

The mean of `ibis.greatest(t.a, t.b)` or `ibis.least(t.a, t.b)` was written with the
digits of `a`. Where `b` has more, as a `DECIMAL(18, 2)` beside a `DECIMAL(3, 2)`, a proved
plan could stop with a `ConversionException`. It has the digits of the wider one now
([#6309](https://github.com/AlexanderNenninger/sverify/issues/6309)).
