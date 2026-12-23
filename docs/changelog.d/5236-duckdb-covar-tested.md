### DuckDB's COVAR_* and CORR are tested, not proved

The row for DuckDB's `COVAR_*` and `CORR` in the tables says tested, where 0.11.0 said proved. The proof was about a step with one more rounding than DuckDB's covariance update has. No result changes, and `VAR_*` and `STDDEV_*` stay proved.
