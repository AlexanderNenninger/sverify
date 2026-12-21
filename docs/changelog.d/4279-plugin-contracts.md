### The engine plugin contract names what the core passes

For engine packages, `sverify.profiles.Runtime` now states what the core calls
it with ([#4279](https://github.com/AlexanderNenninger/sverify/issues/4279)):

- `run` and `run_tables` take the keyword `rows` (`"sequence"` or
  `"multiset"`), passed to a runner whose rows are Lean's order, which includes
  every runtime without a dialect. `run` also takes `unchecked` (the plan's
  marks) on an engine whose checker names a marks theorem.
- The tables object `Runtime.ibis()` returns takes `put(name, table, calendar)`
  and checks the listed date and timestamp columns' values.
- `Runtime.merge` may get an Arrow table for either operand, not only the
  store's state.

Nothing changes for sverify's own engines.
