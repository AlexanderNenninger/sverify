### DuckDB runs are refused while `ieee_floating_point_ops` is off

With the setting off, DuckDB raises an error for a zero to a negative power, so a proved plan
with `pow` could fail. Sverify only warned, and said that the plan doesn't rely on the
setting. It now refuses every run on DuckDB with an `EngineSettingsError` that says how to
turn the setting on. The setting is on by default
([#5171](https://github.com/AlexanderNenninger/sverify/issues/5171)).
