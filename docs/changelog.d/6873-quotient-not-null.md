### Snowflake SQL: a quotient of columns without NULLs is proved not NULL

`a / k` of two columns that aren't NULL, with `k >= 1`, wasn't proved not NULL, and a bound such as `v >= 0` on it wasn't proved either. Both are now. A zero divisor still raises ([#6873](https://github.com/AlexanderNenninger/sverify/issues/6873)).
