### Plugins keep sverify's safeguards

- No plugin registers `portable`, or `reference`, its old name. A record
  of either name is skipped with a warning, without being loaded, so the
  portable semantics never reads a plugin's refusal hook
  ([#4277](https://github.com/AlexanderNenninger/sverify/issues/4277)).
- `Report.to_sql` with a writer that has no profile of its own calls its
  `Dialect.refuse_plan`, as a route does for the others.
- The Toy SQL engine template takes DuckDB's profile, its assumed settings
  and its refusals included, and overrides only the checker, the version
  and the translation.
