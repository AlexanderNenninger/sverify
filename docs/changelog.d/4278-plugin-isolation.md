### Installing one engine leaves the others as they were

An engine package installed beside the others no longer changes how sverify
treats them ([#4278](https://github.com/AlexanderNenninger/sverify/issues/4278)):

- A sink records the engine version the routes read, a session's or the
  runtime's own, so an upgrade of an engine whose modules belong to another
  distribution is seen on resume.
- A guard an engine lists runs on it and on every engine that runs all guards;
  another engine listing the same guard takes nothing from DuckDB.
- Snowflake recognises a fired check in its own connector's errors only, so
  another engine's error that quotes a guard's text stays an error.
- An Ibis backend's SQL is read by the engine of the backend's name first; two
  engines that run on the backend's module are refused by name instead of
  failing with a `ValueError`.
