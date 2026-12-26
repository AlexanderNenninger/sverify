### An engine's profile can state its version range

`sverify.engines.Profile` has a new field, `version_range`: the lowest version the profile covers and the first one above it. It is for engines that are services, whose users don't choose the version they run. Inside the range, a verified run on a version outside `versions` warns with `EngineVersionWarning` and marks its route, and outside it the run is refused. Without the field nothing changes, and DuckDB, Polars and Spark don't state it.
