### The engine a call names none for: `SVERIFY_ENGINE`

- A call that names no engine runs plans on the engine the environment variable `SVERIFY_ENGINE` names, or else on the only installed engine that runs plans. With several installed and the variable unset, it raises and names them and the variable ([#5003](https://github.com/AlexanderNenninger/sverify/issues/5003)). DuckDB is no longer the default where Polars is installed beside it.
- No engine plugin says it is the default any more: the record's field `default` is gone. `PLUGIN_API` and `PLUGIN_API_OLDEST` are 20: engine packages need the same release.
- `sverify.testing.cases` needs no engine installed: Lean evaluates the preconditions.
