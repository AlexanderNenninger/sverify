### Engines run plans through the plugin API alone

An engine package runs plans with the same names an engine from outside
sverify can import
([#3396](https://github.com/AlexanderNenninger/sverify/issues/3396)):
- `sverify.engines` exports `Scan` and `EqualityDelete` beside `Native`. `Scan`
  gains `local()`, `local_path` and `widens`.
- `sverify.profiles` exports `PLUGIN_API`, `WEIGHT`, `MERGE_A`, `MERGE_B` and
  `Finite`. An engine checks `profiles.PLUGIN_API` against the revision it
  was built for.
- `sverify.engines.plan` adds `read_tables`, `rename_tables` and
  `engine_plan` for a runtime that takes a plan.
- `sverify.engines.parts` holds the parts store a runtime builds on
  (`PartsStore`, `Backend`, `Part`, `PartsState`, `Lazy`).

Each of these is outside the 1.x promise. `Scan.check_schema` is gone.
`import sverify.engines` no longer loads the engines until a name that
needs them is read.
