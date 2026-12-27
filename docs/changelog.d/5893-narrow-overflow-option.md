### `overflow: SILENT` or `SATURATE` on narrow integers keeps its width under an aggregate

A Substrait plan can ask for integer arithmetic that wraps around (`SILENT`) or clamps (`SATURATE`). Over `INTEGER` columns, in a plan with an aggregate or a `DISTINCT`, DuckDB did it at 64 bits, so `max(a + b)` of 2,000,000,000 twice gave 4,000,000,000 instead of -294,967,296 or 2,147,483,647 ([#5893](https://github.com/AlexanderNenninger/sverify/issues/5893)). It now does it at 32 bits. Only a plan that states the option is affected: SQL and Ibis have no way to ask for it.
