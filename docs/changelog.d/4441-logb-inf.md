### `log(+∞, +∞)` is a domain error

([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441))

- The logarithm of `+∞` to base `+∞` is `∞ / ∞`, a NaN no operation may
  create (D37). The reference now raises a domain error there, and the written
  SQL and Polars plans raise with it. They returned NaN.
