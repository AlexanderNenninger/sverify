### A run stops where an engine's settings were not read

An engine's proof holds under certain session settings. If the engine's package returned no value for one of them, a verified run went on, and could give wrong rows under a setting that nobody had checked. Now the run raises `EngineSettingsError` if the plan relies on that setting, and warns otherwise. DuckDB, Polars, Spark and Snowflake report all of theirs, so this concerns packages from outside sverify.

A run on a session that you pass now always uses that session. For a plan without per-row checks, an engine from outside sverify could run on its own session instead ([#6847](https://github.com/AlexanderNenninger/sverify/issues/6847)).
