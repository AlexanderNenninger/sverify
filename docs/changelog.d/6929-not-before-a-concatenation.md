### Fixed

- SQL: `NOT b IS NULL || 'x'` without parentheses is refused. It was read as
  `(NOT b IS NULL) || 'x'`, a text, where DuckDB negates all of `b IS NULL || 'x'` and gives a
  boolean or an error. Write the parentheses that you mean
  ([#6929](https://github.com/AlexanderNenninger/sverify/issues/6929)).
