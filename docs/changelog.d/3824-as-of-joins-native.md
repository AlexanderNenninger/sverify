### As-of joins run as each engine's own

- `sv.asof_join` and a lifted `ASOF JOIN` run as the engine's sorted as-of
  join on every engine: DuckDB's and Spark's `ASOF JOIN` and Polars's
  `join_asof`
  ([duckdb-asof-join](../engines/duckdb/facts/duckdb-asof-join.json),
  [spark-asof-join](../engines/spark/facts/spark-asof-join.json),
  [polars-join-asof](../engines/polars/facts/polars-join-asof.json)). Before,
  Polars and Spark compared each left row with every right row of its `by`
  group, and so did DuckDB for a join with a `tolerance` or on doubles
  ([#3824](https://github.com/AlexanderNenninger/sverify/issues/3824)).
- Breaking: `sv.asof_join` has no `max_pairs`, and no run counts pairs or
  refuses a join for their number. Remove the argument
  ([Upgrading](upgrading.md#after-010)).
- A `tolerance` runs as that join, then the tolerance's condition on each
  matched pair: a left row's latest earlier row is within the tolerance or
  none is. Where `on - tolerance` overflows, the run raises for a left row
  with a match and returns a left row without one unmatched. Before, it could
  raise for either.
- An engine refuses a join on a column type its as-of join is not probed on,
  such as a time of day: cast the column, or run on another engine. Before,
  such a join ran pairwise.
- At a tie on the right side an engine picks one of the tied rows, which may
  be another one than before. The report already says `deterministic` is
  false there.
- On Spark the join needs `spark.sql.join.asofJoin.enabled`, which is off by
  default in 4.3
  ([spark-asof-join](../engines/spark/facts/spark-asof-join.json)). Sverify's
  own session sets it. On your session, set it with
  `spark.conf.set("spark.sql.join.asofJoin.enabled", "true")`.
- A report's JSON keeps the key `run_checks.asof_max_pairs`, which is always
  null now.
