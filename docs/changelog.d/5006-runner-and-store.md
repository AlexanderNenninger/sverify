### An engine plugin has a `Runner` and a `Store`

- `sverify.profiles.Runtime` is split: `Runner`, a record of functions, runs plans, and `Store`, a class, keeps an incremental pipeline's state. `EnginePlugin.runner` and `EnginePlugin.store` name them in place of `runtime`, and `fired_check` is a field of `Runner` ([#5006](https://github.com/AlexanderNenninger/sverify/issues/5006)).
- An engine that keeps no pipeline state names no store. Before, its runtime left methods abstract. A store that leaves an operation out is refused when the plugin loads.
- `sverify_duckdb.WeightedSQL` is public: the operations of a store that group rows, in DuckDB's SQL, for a store of another engine to take.
