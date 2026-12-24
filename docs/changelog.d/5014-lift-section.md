### An engine's manifest states how its SQL is read

`substrait-check --manifest duckdb` and `--manifest spark` have a `lift` section: what each SQL
function lifts to with the engine's own meaning and with the portable one, with the proved entry
behind each row. `--lift-table` prints the same rows, and names the portable tables
`duckdb-portable` and `spark-portable`, in place of `reference` and `spark-reference`.
`EngineProfile` also states `ownVerdict`, whether a verdict under the engine's own semantics stands
for the engine's own run: DuckDB's does. An engine package adds `ownVerdict := false` to its
`EngineProfile`, and until then its Lean sources don't build. The checker's protocol is 14
([#5014](https://github.com/AlexanderNenninger/sverify/issues/5014)).
