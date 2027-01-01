### Black boxes in conditions and on constants

- A report lists the black boxes of its conditions too, with the laws the verdict trusts. It listed
  only those of the query
  ([#6851](https://github.com/AlexanderNenninger/sverify/issues/6851)).
- `sv.verify` checks a query that calls a black box on constants where Lean has no evaluator for
  it, such as `printf('%d', 1)`. The call may raise, as one over a column; the whole query was
  refused ([#6852](https://github.com/AlexanderNenninger/sverify/issues/6852)).
