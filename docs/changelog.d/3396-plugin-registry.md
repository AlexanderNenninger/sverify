### Plugin conflicts and sharding refusals carry codes

- Two installed engines that read one SQL dialect register neither
  front-end: reading the dialect raises, naming both, instead of one of them
  winning by registry order
  ([#3605](https://github.com/AlexanderNenninger/sverify/issues/3605)).
- A registry conflict raises `sverify.errors.PluginConflictError`
  (`plugin_conflict`), and `run_sharded`'s refusal is
  `sverify.errors.NotShardable` (`not_shardable`). Both are still
  `ValueError`s. A table whose dates the files' statistics leave unshown
  raises `UnsupportedError`
  ([#3623](https://github.com/AlexanderNenninger/sverify/issues/3623)).
- Where DuckDB's writer or runner is needed and the DuckDB engine is not
  installed, the error is `EngineMissingError` naming
  `pip install 'sverify[duckdb]'`
  ([#3624](https://github.com/AlexanderNenninger/sverify/issues/3624)).
- `profiles.runtime` reads each engine's package from the registry instead
  of loading the entry points again
  ([#3602](https://github.com/AlexanderNenninger/sverify/issues/3602)).
- `PLUGIN_API` is now 13: a plugin's `functions` grant names to its own
  engine only (ruling 409), so engine packages need the same release.
