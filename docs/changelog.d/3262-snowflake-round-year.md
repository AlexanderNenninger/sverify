### Snowflake SQL: `ROUND` and `YEAR`

sverify reads `YEAR` of a date or a timestamp, and `ROUND(x)` and `ROUND(x, k)` of a `NUMBER` in Snowflake SQL ([#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). It refuses by name `ROUND` of a `FLOAT`, to tens or hundreds, to more places than the number has, and with a rounding mode.
