# sverify-snowflake

Sverify-snowflake is a working prototype, and so is sverify, which it extends.
Their proofs and code still need a human audit before anyone relies on their
results.

Snowflake is an engine of [sverify](https://alexandernenninger.github.io/sverify/).
Sverify proves a plan under Snowflake's profile (`semantics="snowflake"`),
writes it as Snowflake SQL, with a shim where Snowflake differs from the
portable semantics, and runs it on a Snowflake connection.

`pip install sverify-snowflake[run]` installs the package with the Snowflake
connector. `sverify-snowflake` alone verifies under Snowflake's profile and
writes its SQL, without the connector. Sverify finds the package through its
`EnginePlugin` in the entry-point group `sverify.engines`.
`pip install 'sverify[snowflake]'` installs it with the connector.

## Snowflake SQL

`sv.sql(query, dialect="snowflake")` reads a query written in Snowflake SQL
([what it reads](https://alexandernenninger.github.io/sverify/semantics/portable-semantics.html)).
It refuses what it can't read exactly as Snowflake does, and names the construct. It
assumes Snowflake's defaults for the parameters the report lists, and columns without a
collation. To check an account, run `SHOW PARAMETERS` in the session your queries use,
and `SHOW PARAMETERS LIKE 'DEFAULT_DDL_COLLATION' IN DATABASE` for the database they
read.

## The package

The directory holds the whole engine package:

- `src/sverify_snowflake/`: the plugin (`PROFILE`), with Snowflake's
  profile, its session settings and its check of a fired guard, its SQL
  writer (`dialect`, `SNOWFLAKE`), its SQL front-end (`sql`) and the runner
  on a Snowflake connection (`engine`).
- `Sverify/Snowflake/`, `Main.lean` and `lakefile.lean`: its Lean half, the
  Lake package `sverify-snowflake`. It holds the choice table, the shims,
  `Profile.snowflake`, its lowering, the `Engine` value and its entry. Unlike
  DuckDB's, Polars's and Spark's, it is not built into `substrait-check`. Its
  build prints a [manifest](../../docs/engine-profiles.md#an-engines-manifest), `snowflake.json`.
  The wheel ships it and sverify's own checker loads it, as for any
  [engine from outside](../../docs/templates/engine/outside/).
- `scripts/RegenLoweringSnowflake.lean`: the generator of
  `Sverify/Snowflake/LoweringOn/`.
- `tests/`: its tests. They need the manifest and run in the
  `Snowflake` workflow, outside sverify's test session. The live runs are
  skipped without a connection.

## What is proved and what is tested

The Lean theorems (`Engine.snowflake_sound`) are about the plan the generated
lowering writes. The SQL writer doesn't take its SQL from that lowering yet
([#2979](https://github.com/AlexanderNenninger/sverify/issues/2979)), so tests
alone check the SQL. A report takes sverify's own translation as correct, and
calls a route tested where Snowflake's profile doesn't carry the plan
([what a proved run covers](../../docs/trusted-base.md#what-a-proved-engine-run-covers)).

## Building

You need `lake` ([elan](https://github.com/leanprover/elan)). From the repository root:

```bash
python3 engines/snowflake/hatch_build.py
uv pip install -e python -e "engines/snowflake[run]"
```

The first command builds the Lean half with every proof checked, and writes the manifest beside the package's
Python code. It fails if the manifest doesn't say that the proofs were checked, since sverify would then
call them tested.

The connection is the connector's: `$SNOWFLAKE_CONNECTION_NAME`, else the
connections file's default.

## Snowflake versions

Snowflake upgrades an account by itself, so the profile covers a range of
versions: from 10.40.102 up to, but not including, 11.0. It was checked on
these:

| Version | Checked on |
|---|---|
| 10.40.102 | 2026-11-05 |
| 10.41.102 | 2026-11-19 |
| 10.42.104 | 2026-11-21 |
| 10.44.101 | 2026-12-08 |
| 10.44.109 | 2026-12-25 |

On another version in the range a verified run goes ahead with an
`EngineVersionWarning`, and its route names the version
(`Route.unprobed_version`). Outside the range it is refused. A package that is
already published can't learn that a later version changed a value: the next
release lowers the range's upper bound, and its changelog says so.

A behaviour change bundle can change what an account computes without a new
version. The profile was checked with bundle 2026_07 enabled. A run on an
account with another bundle enabled, or on one whose bundles the role can't
read, goes ahead with an `EngineSettingsWarning`.

To refuse such runs, turn the warnings into errors:
`warnings.simplefilter("error", sverify.errors.EngineVersionWarning)`, and the
same for `EngineSettingsWarning`.
