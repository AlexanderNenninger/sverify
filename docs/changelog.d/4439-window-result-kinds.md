### An expression over a window reads the window's result type

([#4439](https://github.com/AlexanderNenninger/sverify/issues/4439))

- `CAST(AVG(d) OVER () AS BIGINT)` of a decimal read the average at its
  `SUM`'s scale, and gave 1.50000 for 1.5 instead of 1.
- A cast of `LAG(c)` over a named table was refused as a cast from an
  unknown type.
