"""Toy SQL as an engine of sverify, run on DuckDB: the package that
`docs/build-an-engine-plugin.md` builds, step by step.

Toy SQL has DuckDB's syntax, and its `/` of two integers truncates. Its engine
runs plans on DuckDB, so its profile is DuckDB's under another name
(`ToyEngine.lean`, ruling 447). The package brings:

- the front-end (`dialect`): Toy SQL read under `semantics="toysql"` or
  `"portable"`;
- the runner (`runner`): DuckDB's, at Toy SQL's version, behind a token, and
  DuckDB's store for a pipeline's state;
- the profile, which names the checker built over the built-in engines and
  `toysql` (`docs/templates/engine/outside/`).

It brings no writer: DuckDB's SQL is not Toy SQL's where a plan divides, so a
verified plan is written as another dialect's SQL.
"""

from dataclasses import replace
from pathlib import Path

from sverify.engines import EnginePlugin, SQLFrontEnd
from sverify_duckdb import PLUGIN as DUCKDB

from sverify_toysql.dialect import lift_toysql
from sverify_toysql.runner import RUNNER, VERSION

#: `sverify.engines.PLUGIN_API` in the release this package is built against.
BUILT_FOR = 20

#: The checker over the built-in engines and `toysql`, beside this module:
#: the Outside engine workflow copies it here.
CHECKER = Path(__file__).with_name("toysql-check")

PLUGIN = EnginePlugin(
    engine="toysql",
    title="Toy SQL",
    sql=SQLFrontEnd("toysql", lift_toysql, assumes="Toy SQL 0.1.0"),
    runner=RUNNER,
    store=DUCKDB.store,
    built_for=BUILT_FOR,
    # DuckDB's profile, so its refusals hold here too: Toy SQL runs on DuckDB
    # (#4277). The checker states its functions and settings, so without it a
    # call that needs them raises `EngineMissingError`. Only the checker, the version and the
    # translation are Toy SQL's own.
    profile=replace(
        DUCKDB.profile,
        checker=CHECKER if CHECKER.is_file() else None,  # None: sverify's own
        versions=(VERSION,),
        translation="DuckDB's lowering and SQL writer: Toy SQL runs on DuckDB",
    ),
)
