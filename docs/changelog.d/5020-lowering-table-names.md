### The checker's lowering table names every engine alike, and `--entry` is gone

`substrait-check --lowering-table` gives DuckDB's templates under `duckdb`, where it gave them under `on`, the
setting they are for. An engine from outside can now be named `on`, and not `floor`. The coverage command is
`--lowering-coverage-<engine>` for each engine: DuckDB's was `--lowering-coverage`, and its lines no longer begin
with the setting.
([#5020](https://github.com/AlexanderNenninger/sverify/issues/5020)).

`substrait-check --entry` is removed. A function with a parameter is a case with holes in the lowering and in an engine's manifest, and
`sverify.sql.lowering.entry` fills them ([#5405](https://github.com/AlexanderNenninger/sverify/pull/5405)).
