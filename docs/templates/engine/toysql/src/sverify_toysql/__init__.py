"""Toy SQL as an engine of sverify, run on DuckDB: the package that
`docs/build-an-engine-plugin.md` builds, step by step.

Toy SQL has DuckDB's syntax, and its `/` of two integers truncates. Its engine
runs plans on DuckDB, so its profile is DuckDB's under another name
(`ToyEngine.lean`, ruling 447). The package brings:

- the front-end (`dialect`): Toy SQL read under `semantics="toysql"` or
  `"portable"`;
- the runtime (`runtime`): DuckDB's, at Toy SQL's version, behind a token;
- the profile, which names the checker built over the built-in engines and
  `toysql` (`docs/templates/engine/outside/`).

It brings no writer: DuckDB's SQL is not Toy SQL's where a plan divides, so a
verified plan is written as another dialect's SQL.
"""

from sverify.profiles import PLUGIN_API

#: `sverify.profiles.PLUGIN_API` in the release this package is built against.
BUILT_FOR = 18

if PLUGIN_API != BUILT_FOR:
    raise ImportError("sverify-toysql needs the sverify it was built for")

from dataclasses import replace  # noqa: E402
from pathlib import Path  # noqa: E402

from sverify.profiles import ProfilePlugin, SQLFrontEnd  # noqa: E402
from sverify_duckdb import PLUGIN as DUCKDB  # noqa: E402

from sverify_toysql.dialect import lift_toysql  # noqa: E402
from sverify_toysql.runtime import VERSION, ToysqlRuntime  # noqa: E402

#: The checker over the built-in engines and `toysql`, beside this module:
#: the Outside engine workflow copies it here.
CHECKER = Path(__file__).with_name("toysql-check")

PLUGIN = ProfilePlugin(
    "toysql",
    title="Toy SQL",
    sql=SQLFrontEnd("toysql", lift_toysql, assumes="Toy SQL 0.1.0"),
    runtime=ToysqlRuntime,
    # DuckDB's profile, so its settings and refusals hold here too: Toy SQL
    # runs on DuckDB (#4277). Only the checker, the version and the
    # translation are Toy SQL's own.
    profile=replace(
        DUCKDB.profile,
        checker=CHECKER,
        versions=(VERSION,),
        translation="DuckDB's lowering and SQL writer: Toy SQL runs on DuckDB",
    ),
)
