### Conditions keep their numbers exact

([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475))

- `sv.approx` keeps an integer column's bounds exact. A zero tolerance at
  `2**53 + 1` no longer selects `2**53`.
- An `sv.approx` whose tolerance moves no bound, zero or below the doubles'
  spacing, is an exact comparison for the routes, as the comparison without
  `approx` is.
- `sv.threshold` accepts a comparison only where it holds both as doubles and
  as written: `<= -1e-400` is `<= -0.0` as a double, which a measure of 0
  meets.
- The contradiction hint compares a `DOUBLE` column with the double each
  literal rounds to, so `x >= 0.10000000000000001` and `x <= 0.1` are no
  contradiction.
- A duration finer than a microsecond, such as `"PT1.0000006S"`, is refused.
  It was rounded, up as often as down.
