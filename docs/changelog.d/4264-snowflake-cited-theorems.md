### Snowflake's rows cite theorems that state their claims

Snowflake's integer `SUM` row cites a theorem that states the checked sum's
range and raise, and its `float_overflow` aggregates have rows of their own:
a double `SUM` is proved by `Shim.sum_unexplained`, and a variance or
covariance is now reported as tested, not proved
([#4264](https://github.com/AlexanderNenninger/sverify/issues/4264)).
