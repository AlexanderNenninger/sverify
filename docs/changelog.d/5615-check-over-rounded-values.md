### A check of an assumed `SUM` over values that an engine's rounding decided is refused

Under an engine's own semantics (`semantics="duckdb"`, `"polars"` or `"spark"`), a run whose assumed precondition is a `SUM` of integers or decimals that fits its type is now refused where a rounded double decides the values the `SUM` adds up, as in `SUM(CASE WHEN a > 1 THEN n END)` over an `AVG(x) AS a`, or `SUM(CAST(s AS BIGINT))` over a `SUM` of doubles ([#5615](https://github.com/AlexanderNenninger/sverify/issues/5615)). The check and the run each compute the double, so the check could pass on values the run doesn't add up. No run is known where that happened.

- Until now sverify refused such a run only where the double decided which rows the check reads.
- State a bound in `requires` that rules the overflow out, such as bounds on `n` with a row cap, or run with `on_inferred="warn"`.
