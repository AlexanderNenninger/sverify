### Fixed

- A condition on `~` of a list's length, such as `~_.items.length() < 0`, no longer makes a sink that
  DuckDB writes refuse good rows. A map's length in a condition that Ibis runs, as in `violations()`
  on your own connection, is signed too, so bad rows no longer pass (#6795).
