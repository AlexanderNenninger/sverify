### A comparison of lists isn't proved under DuckDB's own semantics

- `[1, NULL] < [1, 3]` is NULL in the portable semantics and FALSE in DuckDB. Under
  `semantics="duckdb"`, sverify called a plan with such a comparison proved, and its run gave the
  NULL. The plan is now unproved and its run is refused, with a message that names
  `semantics="portable"`
  ([#5628](https://github.com/AlexanderNenninger/sverify/issues/5628)).
  This holds for `<`, `<=`, `>`, `>=`, `BETWEEN`, `greatest` and `least` of two lists or structs.
  It also isn't proved under Polars's, Spark's or Substrait's semantics.
- Under the portable semantics such a plan is still proved. Its report lists `list_null_order`
  among the options it depends on, and its route on DuckDB names the rewrite, `list_lt`.
