### DuckDB's COVAR_* and CORR and Spark's VAR_* and STDDEV_* are tested, not proved

The rows for DuckDB's `COVAR_*` and `CORR` and for Spark's `VAR_*` and `STDDEV_*` in the tables say tested, where 0.11.0 said proved. The proofs were about a step that DuckDB's covariance update and Spark's variance update do not run: DuckDB rounds the update once, and Spark writes it as `delta * (delta - deltaN)`. No result changes. DuckDB's `VAR_*` and `STDDEV_*` and every other row stay proved.
