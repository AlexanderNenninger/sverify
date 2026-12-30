### Polars refuses a comparison of a quotient in a lambda, as on a column

`t.l.map(lambda e: e / 49.0 >= 1.0)` was accepted on Polars, while `t.x / 49.0 >= 1.0` was refused: Polars may round such a quotient differently, and a comparison, a `round` or a `sign` of it can then give another value. The rule now holds inside a lambda too ([#6669](https://github.com/AlexanderNenninger/sverify/issues/6669)). No wrong row was found, in 0.13.0 or on main. A function of the element itself, such as `e >= 1.0`, runs as before, and so does a lambda that returns the quotient.
