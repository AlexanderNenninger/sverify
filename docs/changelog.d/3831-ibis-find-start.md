### `find` from a computed or negative start is refused

- An Ibis `s.find(t, start)` now needs `start` to be a non-negative integer
  constant. A negative start has no agreed meaning: Ibis on DuckDB counts it
  differently from `verify`. The refusal message names two fixes: give the
  start as a constant, or slice the string before the `find`
  ([#3831](https://github.com/AlexanderNenninger/sverify/issues/3831)).
- [The Ibis frontend](reference-semantics.md#the-ibis-frontend) now lists the
  other places where `verify` differs from Ibis on DuckDB: time `truncate`,
  `date - date` compared with an interval, `<<` of a negative number, `corr`
  of one pair, `sign` of NaN, and `argmin` and `argmax` with NULLs.
