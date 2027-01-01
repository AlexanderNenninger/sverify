A report runs on an installed engine only under the manifest it was made with. If you
edit the engine's manifest while a process holds a report, verify the plan again: the run stops
with `RouteError` and names both seals. `Report.route` says the same for a report read back from JSON. Runs on DuckDB, Polars
and Spark aren't affected.
