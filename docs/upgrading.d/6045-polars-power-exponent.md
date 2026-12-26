A node on Polars whose query has `x ** y`, `pow` or `power` of doubles, where the exponent isn't a
constant in the call, stops with an `UnsupportedError` at its first refresh with this release
([#6045](https://github.com/AlexanderNenninger/sverify/issues/6045)). A constant that the query
first puts in a column counts as a column. So does such a power in a condition that sets rows aside
(`on_violation="quarantine"`). The stored table stays as it is. An earlier release could stop such a
node at a small update.

- If the exponent is always the same, write it in the call, as in `x ** 3.0`.
- Otherwise refresh the node on DuckDB or Spark, into a new sink: the table that Polars wrote can
  hold other last digits, and a refresh of it there could stop too.
