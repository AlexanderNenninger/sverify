### A run on a Spark session checks a `HAVING` on a sum of doubles

`report.run(con, engine)` skipped the
[check of a threshold on a double sum](float-bounds.md) where the engine was given
as a Spark session, or as a name in capitals such as `"DUCKDB"`. A group whose sum
is close to the threshold could then be returned though it doesn't pass, or be
missing, without a message: `HAVING SUM(x) > 1000` returned a group of ten thousand
times 0.1. Such a run now raises `PreconditionError`, as one with `"spark"` did
([#6016](https://github.com/AlexanderNenninger/sverify/issues/6016)). A refresh
always made the check.

- The postconditions that `on_unproved="check"` leaves to the output are now checked on
  the session given to `run`, and no longer on sverify's own
  ([#6017](https://github.com/AlexanderNenninger/sverify/issues/6017)).
- A session object that counts as false is used, and no longer replaced with the
  connection's engine.
