### `arg_min` and `arg_max` run on DuckDB without the grouping key in the output

`SELECT arg_min(s, i) FROM t GROUP BY a` was proved and then stopped on DuckDB before it ran, with "the unchecked
expressions are for another plan" ([#6768](https://github.com/AlexanderNenninger/sverify/issues/6768)). It now runs, as
it did with `a` in the output.
