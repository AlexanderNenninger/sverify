A square root, logarithm, `asin`, `acos`, power or division whose argument is computed from a
sum, a mean or a statistic of doubles is refused with a `RouteError` where the engine's rounding
may take the argument out of the function's domain, as in `(0.1 - mean).sqrt()`. Keep the
argument inside by a margin, for example `ibis.greatest(0.1 - mean, 0.0).sqrt()`, or compute it
from exact values such as decimals.

An operation that may overflow on the engine alone is refused as well, which concerns only
values close to the largest double, about 1.8e308. State a tighter bound on the column in
`requires`.
