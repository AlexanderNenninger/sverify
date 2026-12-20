### Sources, sinks, `asof_join` and `sv.sql` no longer drop data or error types

- A `Batch` refuses `deletes` unless its kind is `"changes"`, and refuses an
  unknown kind when it is built. An `"append"` or `"snapshot"` batch used to
  drop the deletes while its cursor moved past them
  ([#4271](https://github.com/AlexanderNenninger/sverify/issues/4271)).
- A `Sink` subclass that defines `committed()` and not `contract()` is
  refused when the class is defined. Nothing calls `committed()` since it
  became `contract(version=None)`, so such a sink wrote each state again
  after a restart. The `sverify.io` docs name `contract` now.
- `asof_join` keeps a column named `_asof_row` or `_asof_rank`: its own
  helper columns take names neither input has.
- `sv.sql` raises `PluginConflictError`, with its `plugin_conflict` code,
  when two installed plugins read the dialect, rather than a plain
  `ValueError`.
