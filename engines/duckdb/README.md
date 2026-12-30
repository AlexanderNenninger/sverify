# <picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/AlexanderNenninger/sverify/main/python/assets/logo-dark.svg"><img src="https://raw.githubusercontent.com/AlexanderNenninger/sverify/main/python/assets/logo.svg" alt="" width="40" height="40"></picture> sverify-duckdb

Sverify-duckdb is a working prototype, and so is sverify, which it extends.
Their proofs and code still need a human audit before anyone relies on their
results.

DuckDB is one of the engines of [sverify](https://alexandernenninger.github.io/sverify/).
Sverify writes a proved plan as DuckDB SQL and runs it on the process's DuckDB
database. The SQL comes from a lowering whose entries are proved against a
model of DuckDB's functions. The writer that prints it is tested
([what a proved run covers](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/docs/trusted-base.md#what-a-proved-engine-run-covers)).

`pip install 'sverify[duckdb]'` installs this package with DuckDB, to run
plans (`sverify-duckdb[run]`). `sverify-duckdb` alone reads and writes DuckDB's
SQL without DuckDB, and the other engine packages bring it for that. Sverify finds the package through its
`EnginePlugin` in the entry-point group `sverify.engines`.

The directory is one engine package of #1189:

- `src/sverify_duckdb/`: the plugin (`PLUGIN`) with the table store
  (`DuckDBStore`), the dialect (`dialect`: `DUCKDB`) and the runner (`engine`).
- `facts/`: what DuckDB does at each of the core's options, the evidence for
  `Profile.duckdb` ([DuckDB's characterization](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/engines/duckdb/facts/README.md)).
- `replay/`: the replay of DuckDB's sqllogictests, one ledger per area, the
  fuzz findings and the probes the facts cite.
- `tests/`: its tests, which run in sverify's test session
  (`python/pyproject.toml`'s `testpaths`).
- `Sverify/DuckDB/` and `lakefile.lean`: its Lean half, the Lake package
  `sverify-duckdb` ([the proof map](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/docs/proofs.md)). On the core, the
  analysis and engines-common alone, it holds:
  - `Profile.duckdb` and the SQL printer's model;
  - the black boxes and the choice table;
  - the lowering, its generated entries and the lemmas they compute with;
  - `Engine.duckdb`.

  It also holds the SQL lift (`Lift/`) with its generated entries.
