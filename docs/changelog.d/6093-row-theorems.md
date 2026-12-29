### A row of an engine's table cites a theorem about that row

Nine rows cited a theorem that says nothing about them
([#6093](https://github.com/AlexanderNenninger/sverify/issues/6093)). A report prints these theorems beside an
engine's evidence, and `substrait-check --options` and [realizability.md](realizability.md) list them.

- Spark's integer `SUM` named a theorem about a sum of no values. It now names `Spark.partial_sums_fit`, by which no
  partial sum leaves `DECIMAL(38,0)`.
- Spark's five rows for `power` and `atan2` of doubles, which sverify refuses there, are no longer marked proved.
- DuckDB's and Spark's `round(x, d)` and Spark's `substring` from a start below 1 are no longer marked proved: the
  theorem takes the engine's own call as the portable one, and the engine's differs on some inputs. sverify writes its
  own form there, tested against the portable semantics, so results stay the same.

No verdict, bound or refusal changes. The build now checks what each row cites.
