### A checker older than sverify is refused instead of misread

- The checker protocol is now 4. A `substrait-check` built for an earlier
  version is refused at startup with a message to rebuild it.
- A checker whose `--options` tables lack a key or an `agg_nulls` row that
  sverify reads is also refused.
- Before this change, a development checker built from an older commit
  answered with the same protocol and could lead the DuckDB writer to keep a
  NULL that `first`, `last` or `arg_min` should skip
  ([#3843](https://github.com/AlexanderNenninger/sverify/issues/3843)).
  Released checkers were not affected, since a release ships its own.
