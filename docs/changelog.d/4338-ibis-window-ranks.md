### Ibis window functions: ranks inside expressions, and frames

`row_number()`, `rank()`, `dense_rank()` and `ntile()` count from 0 also
inside an expression, such as `row_number().over(...) == 0`
([#4338](https://github.com/AlexanderNenninger/sverify/issues/4338)), and `first(order_by=)` and `last(order_by=)` in a window
read the window's frame ([#4339](https://github.com/AlexanderNenninger/sverify/issues/4339)).
