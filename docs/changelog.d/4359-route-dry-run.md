### A route refuses what its engine's writer or translator refuses

A route used to admit a plan by its function names, and the run refused it later. It now writes the plan for the engine, or translates it for Polars, without running it, and refuses it there with the writer's reason. Under `route="auto"`, such a plan goes to the next engine instead of failing at the run. The SQL that this check writes is kept, and a run with the same options reuses it.

For engine packages: `Runtime.refuse_plan` is new, an optional hook for an engine without a SQL dialect, and `Dialect.refuse_plan` dry-runs the writer by default. Both are part of plugin interface 19, which the next release ships. ([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359))
