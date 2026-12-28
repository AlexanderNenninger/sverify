### Reports and JSON no longer say "proved" where something isn't

- `sverify-dbt check --format json` said `"status": "proved"` for every
  exit 0, also where a test wasn't proved and `--fail-on` let it pass. The
  `status` is now `not_proved` there, `unsupported` where only a model that
  sverify can't read is left, and `proved` where every test and constraint
  is. `sverify explain --format json` says `ok`, since it verifies nothing.
  The exit codes stay ([#6325](https://github.com/AlexanderNenninger/sverify/issues/6325)).
- Under `semantics="duckdb"`, `"polars"` or `"spark"`, a report could say
  NOT proved in its first line and "own profile: proved" in its details.
  `Report.meaning` left out `max_rows`, `unique`, runtime errors and
  preconditions the proof needs. It now counts them all, also in a report
  read back from an older release's JSON ([#6326](https://github.com/AlexanderNenninger/sverify/issues/6326)).
- Error bounds in reports, routes and hints are rounded up: a bound of
  1.04e-07 was shown as `1e-07`, less than what is proved. The hint for a
  comparison that fails only by rounding now says how far the column may
  pass the number, "x is proved to exceed 1 by at most 5.01e-07", in place of
  "within 5e-07 of 1". The stored bounds and the verdicts were right
  ([#6328](https://github.com/AlexanderNenninger/sverify/issues/6328)).
