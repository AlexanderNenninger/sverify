### A postcondition that may raise is not proved

- sverify proves a postcondition only where evaluating it raises on no row
  the preconditions allow. `x + 1 > 0` was proved where `x` could be the
  largest BIGINT, though `x + 1` overflows there
  ([#4469](https://github.com/AlexanderNenninger/sverify/issues/4469)).
  Such a postcondition is now not proved, with the reason `"may_raise"`,
  and it no longer proves a precondition from table metadata.
