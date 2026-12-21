### Constants mean what a column holding them means

([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441))

- `-CAST(-128 AS TINYINT)` wraps, as `-x` of a `TINYINT` column holding -128
  does. It folded to 128 in a `TINYINT` column, and the plan was proved.
- `TRY_CAST(1000 AS TINYINT)` is NULL instead of a parse error.
- `CAST(-(2.5) AS BIGINT)` is -2 instead of a refusal.
- A constant integer cast to a timestamp outside the calendar (D32)
  overflows.
