### Ibis windows, intervals and logarithms that Ibis on DuckDB doesn't run

([#4352](https://github.com/AlexanderNenninger/sverify/issues/4352))

- `log(2.0)` and `log(10.0)` verify as `LN(x) / LN(b)`, as Ibis writes a
  float base. They failed in the checker before.
- An aggregate over an aggregate with `quantile([q1, q2])` verifies. It was
  refused as reading columns from outside its input.
- Refused, where Ibis on DuckDB raises or the plan read something else:
  `lag` and `lead` by an interval or a column's offset, an interval bound of
  a RANGE frame over a sort key that isn't a date or timestamp, a cast of an
  integer to an interval of weeks (use `n.as_interval("W")`), and `delta`
  with a unit from a column.
