### Ibis: narrow integer casts and approximate quantiles

A cast of a double to an integer narrower than `int64` checks the target's
range: `try_cast` gives NULL and `cast` raises past it
([#4345](https://github.com/AlexanderNenninger/sverify/issues/4345)).
`approx_quantile` of several fractions is refused like that of one
([#4346](https://github.com/AlexanderNenninger/sverify/issues/4346)).
