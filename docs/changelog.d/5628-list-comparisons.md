### A report names how a comparison of lists treats a NULL element

- A plan that compares two lists or structs with `<`, `<=`, `>`, `>=`, `greatest` or `least` now
  lists `list_null_order` among the options it depends on
  ([#5628](https://github.com/AlexanderNenninger/sverify/issues/5628)). `[1, NULL] < [1, 3]` is
  NULL in the portable semantics and FALSE in DuckDB. On DuckDB the plan is still proved, and its
  route now names the rewrite `list_lt` that gives the NULL.
- Under `semantics="duckdb"`, `"polars"`, `"spark"` or `"substrait"`, such a plan is no longer
  proved: sverify computes the portable answer, which isn't the one of these semantics.
