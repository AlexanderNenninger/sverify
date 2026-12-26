### An INTEGER cast to BIGINT keeps its 64 bits beside another subquery

Arithmetic on an `INTEGER` column cast to `BIGINT` was checked at 32 bits if a later
subquery had an `INTEGER` column in the same place, so the query was refused for overflow,
or stopped with a `PreconditionError`. The same went for a `BIGINT` constant beside a
`TINYINT` one of the same value, and for two `CASE`s of constants. All are checked at 64
bits now ([#6186](https://github.com/AlexanderNenninger/sverify/issues/6186)).
