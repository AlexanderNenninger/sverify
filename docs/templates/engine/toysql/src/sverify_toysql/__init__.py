"""Toy SQL as an engine of sverify, run on DuckDB: the package that
`docs/build-an-engine-plugin.md` builds, step by step.

Toy SQL has DuckDB's syntax, and its `/` of two integers truncates. Its engine
runs plans on DuckDB, so its profile is DuckDB's under another name
(`ToyEngine.lean`, ruling 447). The package brings:

- the front-end (`dialect`): Toy SQL read under `semantics="toysql"` or
  `"portable"`;
- the runner (`runner`): DuckDB's, at Toy SQL's version, behind a token, and
  DuckDB's store for a pipeline's state;
- the profile, which names the manifest that the Lean package prints
  (`docs/templates/engine/outside/`) and sverify's own checker loads.

It brings no writer: DuckDB's SQL is not Toy SQL's where a plan divides, so a
verified plan is written as another dialect's SQL.
"""

from dataclasses import replace
from pathlib import Path

from sverify.engines import EnginePlugin, SQLFrontEnd
from sverify_duckdb import PLUGIN as DUCKDB

from sverify_toysql.dialect import lift_toysql
from sverify_toysql.runner import RUNNER

#: `sverify.engines.PLUGIN_API` in the release this package is built against.
BUILT_FOR = 21

#: Toy SQL's manifest, which `lake run manifest toysql` prints for one release of
#: sverify. Without the file, sverify refuses the engine and names the path.
MANIFEST = Path(__file__).with_name("toysql.json")

PLUGIN = EnginePlugin(
    engine="toysql",
    title="Toy SQL",
    sql=SQLFrontEnd("toysql", lift_toysql, assumes="Toy SQL 0.1.0"),
    runner=RUNNER,
    store=DUCKDB.store,
    built_for=BUILT_FOR,
    # DuckDB's profile, so its refusals hold here too: Toy SQL runs on DuckDB
    # (#4277). The manifest states its functions, settings and versions.
    profile=replace(
        DUCKDB.profile,
        manifest=MANIFEST,
        translation="DuckDB's lowering and SQL writer: Toy SQL runs on DuckDB",
    ),
)
