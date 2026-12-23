### Engine docs and facts match the code

The DuckDB page now says that a settings mismatch refuses a run only where the
plan relies on the setting, and warns otherwise, and that conversions between
a naive timestamp and a UTC instant are written. `sverify.engines.plan.to_sql`
documents `finite="aggregates"` for a plan verified with `semantics="duckdb"`,
which keeps the aggregates' overflow check as a run does. Several engine facts
cite their current tests and code
([#4359](https://github.com/AlexanderNenninger/sverify/issues/4359)).
