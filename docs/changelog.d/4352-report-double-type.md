### `Report.output` states a decimal combined with a double as a double

([#4352](https://github.com/AlexanderNenninger/sverify/issues/4352))

- Ibis declares `d + f`, of a decimal `d` and a double `f`, as the decimal,
  while the plan computes the double that Ibis's DuckDB SQL computes.
  `Report.output` now states `float64` for these columns, the type the run
  returns: arithmetic, `coalesce`, `ifelse`, `greatest`, `abs` and `sum` of
  such a value. No plan or result changes.
