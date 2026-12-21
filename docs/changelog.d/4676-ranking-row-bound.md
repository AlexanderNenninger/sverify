### A declared row bound bounds the ranking functions

`ROW_NUMBER`, `RANK`, `DENSE_RANK` and `NTILE` are now at most the rows of
their window's input, so `sv.max_rows(n)` bounds them by `n`. A cast of a
rank to `INT` under `max_rows` below 2^31 is proved instead of left to a
check on the data, and so is a postcondition such as `rn <= n`
([#4676](https://github.com/AlexanderNenninger/sverify/issues/4676)).
