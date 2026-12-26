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

The directory holds the whole engine package:

- `src/sverify_snowflake/`: the plugin (`PROFILE`), with Snowflake's
  profile, its session settings and its check of a fired guard, its SQL
  writer (`dialect`, `SNOWFLAKE`) and the runner on a Snowflake connection
  (`engine`).
- `Sverify/Snowflake/`, `Main.lean` and `lakefile.lean`: its Lean half, the
  Lake package `sverify-snowflake`. It holds the choice table, the shims,
  `Profile.snowflake`, its lowering, the `Engine` value and its entry. Unlike
  DuckDB's, Polars's and Spark's, it is not built into `substrait-check`: the
  package builds a checker of its own, `substrait-check-snowflake`, which is
  `checkerMain` over `builtinEntries ++ [snowflake]`, as an engine from outside
  does ([engines from outside](../../docs/templates/engine/outside/)).
- `scripts/RegenLoweringSnowflake.lean`: the generator of
  `Sverify/Snowflake/LoweringOn/`.
- `tests/`: its tests. They need the package's checker and run in the
  `Snowflake` workflow, not in sverify's test session. The live runs are
  skipped without a connection.

## What is proved and what is tested

The SQL this package writes is tested, not proved. The Lean theorems
(`Engine.snowflake_sound`) are about the plan the generated lowering writes,
and the SQL writer doesn't take its SQL from that lowering yet
([#2979](https://github.com/AlexanderNenninger/sverify/issues/2979)). So a
report on Snowflake calls its route tested.

## Building

```bash
cd engines/snowflake
lake build substrait-check-snowflake
uv pip install -e ../../python -e ".[run]"
```

The connection is the connector's: `$SNOWFLAKE_CONNECTION_NAME`, else the
connections file's default.
