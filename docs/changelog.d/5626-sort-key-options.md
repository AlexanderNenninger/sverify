### A report names the options a sort key's order depends on

- A plan that sorts by a double now lists `nan_order` and `zero_sign` among the options it
  depends on, and one that sorts by a list or a struct lists `list_null_order`. That covers
  `ORDER BY`, a window's order and an ordered aggregate
  ([#5626](https://github.com/AlexanderNenninger/sverify/issues/5626)).
  How an engine sorts NaN and the two zeros is tested, not proved, so some plans that sort by a
  double move from `proved` to `tested` evidence, such as the catalogue's `h2o-groupby-q8`,
  `pa-ntile-free-spenders` and `win-ntile-quartiles`. Their results don't change.
- Under `semantics="substrait"`, a plan that sorts by a double is no longer proved, since
  Substrait leaves NaN's place in the order open.
- The checker refuses a Substrait plan that searches a list for a value with `list_contains` or
  `list_position` where either may hold a double. The SQL and Ibis front ends already refused it.
- Polars and Spark refuse a sort by a list or a struct before the query is written, and the message
  says why. For a struct on Polars, the error is now a `RouteError`, as it is for a list.
