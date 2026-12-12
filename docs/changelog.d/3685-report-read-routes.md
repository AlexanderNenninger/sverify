### The report names how each input table was read

After `report.run(con, engine)`, the engine's route names how the engine read
each input table: `native` with its own reader (Parquet files, a table DuckDB
holds), `arrow` as an Arrow table sverify hands it, or `refused`, each with the
reason. `Route.read_routes` holds them, the report's JSON keeps them under the
route's `read_routes` key, and `report.details()` prints one `reads` line per table
([#3685](https://github.com/AlexanderNenninger/sverify/issues/3685)).
