### Ibis: integers with a constant like 0.1 are computed exactly

`t.n * 0.1` of an integer column `n`, and `+`, `-` and `%` with such a constant, are the
exact decimals DuckDB computes for the SQL Ibis writes. They were computed in double, so a
proved plan could return other rows than Ibis on DuckDB: `t.filter(t.n * 0.1 == 0.3)` lost
the row with 3, and `t.n % 0.1` was 0.0999… in place of 0
([#5616](https://github.com/AlexanderNenninger/sverify/issues/5616)).

- The column in the result is a `float64`, as Ibis types it: the double nearest the exact
  number.
- `floor`, `ceil`, `round`, `sum`, `min`, `max`, comparisons, `ifelse`, `coalesce` and
  `greatest` of such a number are exact too. Beside a double column, and in `/`, `mean`,
  `var` or `sqrt`, it becomes a double.
- `median` and `quantile` of such a number, a list of them, and a product with more than 38
  decimal places are refused. `t.n.cast("float64") * 0.1` computes in double, as before.
- A float32 constant, `ibis.literal(0.1, "float32")`, is read as that decimal too: it was
  rounded to a float32 first, so `t.d == ibis.literal(0.1, "float32")` of a double column
  `d` missed 0.1. It is a float32 in the result; its `min` or `max`, a float32 column beside
  one like `1e-05` used in a later step, and its column after a join or beside another
  constant in a `union`, are refused.
