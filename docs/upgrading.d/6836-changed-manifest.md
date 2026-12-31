A report runs on an installed engine only under the manifest it was made with. If you keep a
report, as JSON or in a long process, and then upgrade or edit the engine's package, verify
the plan again: the run stops with `RouteError` and names both seals. Runs on DuckDB, Polars
and Spark aren't affected.
