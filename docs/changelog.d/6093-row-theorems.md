### A row of an engine's table cites a theorem about that row

Seven rows cited a theorem that says nothing about them
([#6093](https://github.com/AlexanderNenninger/sverify/issues/6093)). A report prints these theorems beside an
engine's evidence, and `substrait-check --options` and [realizability.md](realizability.md) list them.

- Spark's integer `SUM` named a theorem about a sum of no values. It now names `Spark.partial_sums_fit`, by which no
  partial sum leaves `DECIMAL(38,0)`.
- Spark's five rows for `power` and `atan2` of doubles, which sverify refuses there, are no longer marked proved.
- DuckDB's `round(x, d)` is no longer marked proved: the theorem covers 2.0.0's formula, and 2.0.1 rounds some midpoints
  another way. sverify writes the formula itself on 2.0.1, so results stay the same.

No verdict, bound or refusal changes. The build now checks what each row cites.
