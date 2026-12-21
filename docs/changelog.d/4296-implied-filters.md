### Sources with table-wide conditions are read whole

A source with a `unique`, `max_rows` or `arrives_within` precondition, or
with an `on_violation` policy, no longer gets the predicate a node's query
implies on it. Those conditions are decided on every row, and the skipped
files could hide a duplicate key or a late row. Before, a 2025 order could
be skipped and its 2026 twin published instead of both being set aside
([#4296](https://github.com/AlexanderNenninger/sverify/issues/4296)).
