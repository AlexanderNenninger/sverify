### A report's first line no longer mentions how sverify was built

With a development build of sverify, a proved report began "proved by a checker whose generated proofs are unchecked". It now begins "proved", as with a released wheel. `Report.details()` names a development build in a line of its own, and the JSON keeps `checker.generated_proofs` ([#6093](https://github.com/AlexanderNenninger/sverify/issues/6093)).

A route's `why` no longer says how sverify's translation to DuckDB, Polars or Spark is proved or tested. [The trusted base](trusted-base.md) says that.
