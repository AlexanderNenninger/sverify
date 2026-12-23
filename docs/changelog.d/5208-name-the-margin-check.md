### The threshold check is named wherever a plan is handed out

A plan with a `HAVING` on a `SUM` or `AVG` of doubles is proved where no group lies within its bound of the threshold, which `report.run` checks on the data. `report.to_sql()` and `node.to_sql()` now start with a comment that names the condition, the manifest of `to_substrait()` holds it under `run_checks`, and `str(report)` lists it with the checks of a run. Before, only `report.details()` named it ([#5208](https://github.com/AlexanderNenninger/sverify/issues/5208)).
