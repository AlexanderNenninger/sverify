### Engine stores keep the user's columns and find their files

- A sink skips a refresh only when its last commit read every source at the
  version this refresh reads, or later. Before, it compared the sum of the
  versions, and so skipped a state of other versions with the same sum.
- The Polars and Spark stores name their helper columns apart from the
  user's. A column named `__copy`, `__k0` or `__n` is no longer overwritten
  or dropped, and Spark checks a unique key named `count`.
- A state location whose path holds `[`, `*`, `?` or `{` is read as a path,
  not a pattern. Its parts no longer count as empty and get dropped.

Part of [#4321](https://github.com/AlexanderNenninger/sverify/issues/4321).
