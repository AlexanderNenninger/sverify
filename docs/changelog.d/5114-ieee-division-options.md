### A DuckDB-verified division no longer transfers to an engine that divides differently

([#5114](https://github.com/AlexanderNenninger/sverify/issues/5114))

- Under `semantics="duckdb"`, a plan that divides doubles is refused on
  Polars and Spark where the engine may give another value or raise: Polars
  divides by a literal through its reciprocal, and Spark raises on a zero
  divisor. The transfer check read no option at such a division and let the
  plan run as exact. To run it there, verify with `semantics="portable"`.
