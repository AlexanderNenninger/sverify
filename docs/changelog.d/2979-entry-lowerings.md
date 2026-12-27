### `--lowering-table` exports every engine a checker is built with

A checker built over your own engine (`checkerMain`) now prints that engine's templates in
`--lowering-table`, beside DuckDB's, Polars's and Spark's. Before, it printed only those of an engine
loaded from a manifest. The engine's entry states them (`EngineEntry.lowered`). The output for sverify's
own engines is unchanged ([#2979](https://github.com/AlexanderNenninger/sverify/issues/2979)).
