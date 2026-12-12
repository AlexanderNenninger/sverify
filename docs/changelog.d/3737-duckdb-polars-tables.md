### DuckDB and Polars profiles match what the engines compute

- DuckDB's `round` may round half to even (`round_even`), its integer `avg`
  returns a double, and its float division and modulus by zero give NULL when
  `error_on_division_by_zero` is off
  ([#3737](https://github.com/AlexanderNenninger/sverify/issues/3737),
  [#3738](https://github.com/AlexanderNenninger/sverify/issues/3738),
  [#3739](https://github.com/AlexanderNenninger/sverify/issues/3739)).
- Polars's error-side values are the ones Polars returns: `-MIN` and
  `MIN // -1` wrap, `ln(0)` is `-inf`, `x / ±0.0` is IEEE and `atan2` is
  defined everywhere ([#3744](https://github.com/AlexanderNenninger/sverify/issues/3744)).
- DuckDB fact prose now agrees with the table rows it cites
  ([#3742](https://github.com/AlexanderNenninger/sverify/issues/3742)).
