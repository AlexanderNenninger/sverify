### A DuckDB-verified division could run on another engine as exact

([#5114](https://github.com/AlexanderNenninger/sverify/issues/5114))

- A report verified with `semantics="duckdb"` whose plan divides doubles could
  run on Polars or Spark as an exact transfer, though the transfer check read
  nothing about the division. Polars divides by a literal through its
  reciprocal, which can be off in the last bit, so a proved postcondition could
  fail: `x / 3.0` at `x = 2.1` returned 0.7 on Polars and 0.7000000000000001 on
  DuckDB. Releases 0.10.0, 0.10.1 and 0.11.0 do this.
- Such a report is now refused on Polars and Spark, also where the divisor can't
  be zero. To run the plan there, verify it with `semantics="portable"`. Reports
  run on DuckDB are not affected.
