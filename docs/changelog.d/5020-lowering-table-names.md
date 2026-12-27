### The checker's lowering table names every engine alike

`substrait-check --lowering-table` gives DuckDB's templates under `duckdb`, where it gave them under `on`, the
setting they are for. An engine from outside can now be named `on`, and not `floor`. The coverage command is
`--lowering-coverage-<engine>` for each engine: DuckDB's was `--lowering-coverage`, and its lines no longer begin
with the setting. The checker's protocol is 24
([#5020](https://github.com/AlexanderNenninger/sverify/issues/5020)).
