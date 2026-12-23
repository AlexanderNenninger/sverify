### A root or logarithm of a rounded double stays inside its domain, or is refused

An engine rounds a sum or mean of doubles in its own way, and `sqrt(0.1 - mean)` is outside the
root's domain where the engine's mean lies just above 0.1. DuckDB returned NaN and Polars NULL,
although `IS NOT NULL` was proved. The same held for `ln`, `log10`, `log`, `asin` and `acos`.
Such a plan is now refused on the engine, unless the engine's own value is sure to stay inside
the domain. The usual forms still run: a root of a sum or mean of squares or of a variance, a
logarithm of a sum or mean of positive values, and a ratio of two sums
([#5204](https://github.com/AlexanderNenninger/sverify/issues/5204)).

An operation on such a double that may overflow on the engine alone is refused too: a mean
times a constant close to the largest double was infinite on DuckDB under a proved verdict.
For a mean without a row cap the check is a precaution, not a proof
([#5230](https://github.com/AlexanderNenninger/sverify/issues/5230)).
