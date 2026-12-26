If you maintain an engine plugin, split its `Runtime` subclass: a `Runner` runs
plans, and a `Store` keeps an incremental pipeline's state. Before:

```python
class MyRuntime(WeightedSQL, Runtime):
    run = staticmethod(run_plan)
    version = staticmethod(engine_version)

    def merge(self, plan, schema, a, b, *, keep): ...


PLUGIN = EnginePlugin(engine="mydb", runtime=MyRuntime, fired_check=fired, built_for=20)
```

After:

```python
class MyStore(WeightedSQL, Store):
    def merge(self, plan, schema, a, b, *, keep): ...


PLUGIN = EnginePlugin(
    engine="mydb",
    runner=Runner(run=run_plan, version=engine_version, fired_check=fired),
    store=MyStore,
    built_for=20,
)
```

- The class attributes of `Runtime` (`run`, `local`, `credentials`,
  `read_route` and the others) are fields of `Runner` with the same names.
  They take plain functions, without `staticmethod`. `run` is required.
- `fired_check` moves from the record to `Runner`.
- The methods of `Runtime` are methods of `Store`, unchanged.
- An engine that keeps no state leaves `store` out. Sverify skips a plugin whose
  store leaves an operation abstract, or that names a store and no runner, with
  an `EnginePluginWarning`.
- `Store` has two new optional methods for your engine. State
  `memory_limit_error` to have your engine's out-of-memory error raised as
  sverify's `MemoryLimitError`, and `in_place` if `apply` changes a state in
  place. Two more, `content_digest` and `filter_rows`, are only asked of DuckDB's
  store, so leave them out
  ([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)).
- Test your store with `sverify.testing.assert_store(MyStore)`.
- Import `WeightedSQL`, the operations that group rows, from `sverify_duckdb`
  ([#5006](https://github.com/AlexanderNenninger/sverify/issues/5006)).
