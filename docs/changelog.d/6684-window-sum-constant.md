- A filter that compares a window's `SUM` or `AVG` of doubles over the whole partition with a
  constant (`SUM(x) OVER (PARTITION BY k) > 0.5`) now runs, with a check on the data. The plan was
  refused before (#6684).
- Under `semantics="duckdb"` that filter, and one against the row's own value
  (`x > AVG(x) OVER (PARTITION BY k)`), is checked too. A run that went on before now stops with a
  `PreconditionError` where the sum is within its rounding bound of the threshold (#6684).
