### sverify decides nothing by an engine's name

- A run on any engine leaves out its per-row checks only where the checker says that the plan is lowered exactly on it. Before, only Polars was asked. The runs on DuckDB, Polars and Spark are as before. An engine from outside with a guard-free theorem keeps its checks until the checker gives that answer for it ([#2354](https://github.com/AlexanderNenninger/sverify/issues/2354)).
- A refused run on Snowflake no longer points to [#852](https://github.com/AlexanderNenninger/sverify/issues/852), which is closed.
