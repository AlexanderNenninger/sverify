### A filter on a window's sum of doubles is checked on the data

A filter that compares a window's `SUM` or `AVG` of doubles over the whole partition with a constant
(`SUM(x) OVER (PARTITION BY k) > 0.5`) now runs. The plan was refused before
([#6684](https://github.com/AlexanderNenninger/sverify/issues/6684)). The run first checks that no sum is within
its rounding bound of the constant.

Under `semantics="duckdb"` that filter, and one against the row's own value
(`x > AVG(x) OVER (PARTITION BY k)`), has the check too. A run that went on before now stops with a
`PreconditionError` where the sum is within its bound of the threshold. A filter that compares a column with
the window's sum also stops where the partition holds an infinity or a NaN.
`verify(..., on_inferred="warn")` warns in place of the stop.
