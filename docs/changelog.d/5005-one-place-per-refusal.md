### One place for each kind of refusal of an engine plugin

- `EnginePlugin.refuses` alone states the functions an engine refuses. `Dialect.refusals` is gone, and Spark's `atan2` and Snowflake's elementary functions and bit shifts moved into their plugins' records, with the same messages ([#5005](https://github.com/AlexanderNenninger/sverify/issues/5005)).
- `Profile.refuse` is `Profile.refuse_plan`, the name of a writer's and a runner's hook for the same kind of refusal.
