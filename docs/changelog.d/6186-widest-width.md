### An INTEGER cast to BIGINT keeps its 64 bits beside another subquery

Arithmetic on an `INTEGER` column cast to `BIGINT` was checked at 32 bits if a later
subquery had an `INTEGER` column in the same place, so the query was refused for overflow,
or stopped with a `PreconditionError`. The same went for a `BIGINT` constant beside a
`TINYINT` one of the same value, and for two `CASE`s of constants. All are checked at 64
bits now ([#6186](https://github.com/AlexanderNenninger/sverify/issues/6186)).

A plain `INTEGER` column beside an equal one that is cast to `BIGINT` now comes out as
`BIGINT` in either order, with the same values. Until now that depended on the order. A
stored node keeps its column's type.
