### `DENSE_RANK` and `MODE` count the two zeros as one value

([#4441](https://github.com/AlexanderNenninger/sverify/issues/4441))

- `DENSE_RANK() OVER (ORDER BY x)` counted `-0.0` and `0.0` as two ranks, so
  the next value's rank was one too high. `RANK` already counted them as one.
- `MODE(x)` counted `-0.0` and `0.0` apart, so a value with fewer rows than
  the two zeros together could win.
