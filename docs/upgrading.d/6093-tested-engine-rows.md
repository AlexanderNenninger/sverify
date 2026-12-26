`evidence` on a report's route says `tested` for more plans on DuckDB, Polars and Spark,
where 0.12 said `proved`: a check or a formula written by hand counts as tested, also where its
Lean counterpart is proved. `proved_on` in `Report.epsilon` lists Polars and Spark for `VAR_*`
and `STDDEV_*`, and no engine for `COVAR_*`. If you require a proved bound, compute a variance or
a standard deviation on Polars or Spark. `Postcondition.robust_on` no longer names DuckDB for the
sign of a variance or a standard deviation; the postcondition holds there by the engine's facts.
Verdicts, results and refusals are the same. Code that
compares `route.evidence` with `"proved"` should accept both, and take the postconditions from
`report.verdict` ([#6093](https://github.com/AlexanderNenninger/sverify/issues/6093)).
