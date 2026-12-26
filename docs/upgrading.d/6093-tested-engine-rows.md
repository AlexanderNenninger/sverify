`evidence` on a report's route says `tested` for more plans on DuckDB, Polars and Spark,
where 0.12 said `proved`: a check or a formula written by hand counts as tested, also where its
Lean counterpart is proved. `proved_on` in `Report.epsilon` lists no engine for `COVAR_*`, and
Polars and Spark for `VAR_*` and `STDDEV_*`. If you require a proved bound, run a variance or a
standard deviation on Polars or Spark; no engine has one for a covariance. Verdicts, results and refusals are the same. Code
that compares `route.evidence` with `"proved"` should accept both, and take the postconditions
from `report.verdict` ([#6093](https://github.com/AlexanderNenninger/sverify/issues/6093)).
