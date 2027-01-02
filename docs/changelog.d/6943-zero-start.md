### `substring` with a start of 0 is an option, `zero_start`

Spark reads a start of 0 as 1: `substring('hello', 0, 2)` is `'he'` there and `'h'` under the portable semantics, on DuckDB and on Polars. Under `semantics="spark"`, a report on a `substring` whose start may be 0 now names `zero_start` as open. A nonzero constant, a condition in `requires` or a filter that keeps the start from 0 closes it ([#6943](https://github.com/AlexanderNenninger/sverify/issues/6943)).

Rows and verdicts stay the same: such a plan was unproved under Spark's own rules already, for the range of its positions (`substring_range`). The query sverify writes for Spark has always started at position 1 or later, and its route now names that step: `substr_from_one`.
