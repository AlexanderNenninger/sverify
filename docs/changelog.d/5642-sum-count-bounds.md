### `SUM(i) * 0.1` and `COUNT(*) * 0.1` verify

A `COUNT` of any integer column, or of the rows, times a decimal constant is
now `proved`, and a `SUM` of integers times one is `proved_with_checks`. Both
were `unproved`: sverify didn't see that the product's decimal holds every
64-bit integer. The run's check that the `SUM` fits its type covers the
product too, and the report lists the `SUM` alone
([SUM overflow](portable-semantics.md#sum-overflow)). `SUM(i) + 1` stays
`unproved`, as it can leave 64 bits after a `SUM` that fits
([#5642](https://github.com/AlexanderNenninger/sverify/issues/5642)).

`abs(i * 0.1)` is now known to be at least 0, so `sqrt(abs(i * 0.1))` verifies.
