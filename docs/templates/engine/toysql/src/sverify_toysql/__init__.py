"""Toy SQL as an engine of sverify, run on DuckDB: the example of
`docs/how-to-sql-dialect-plugin.md` with an engine profile and a runtime.

Toy SQL has DuckDB's syntax, and its `/` of two integers truncates. Its engine
runs plans on DuckDB, so its profile is DuckDB's under another name
(`ToyEngine.lean`, ruling 447). The package brings:

- the front-end: Toy SQL read under `semantics="toysql"` or `"portable"`;
- the profile, which names the checker built over the built-in engines and
  `toysql` (`docs/templates/engine/outside/`);
- the runtime: DuckDB's, at Toy SQL's version.

It brings no writer: DuckDB's SQL is not Toy SQL's where a plan divides, so a
verified plan is written as another dialect's SQL.
"""

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import sqlglot
import sqlglot.expressions as exp
from sqlglot.dialects.duckdb import DuckDB
from sverify import profiles
from sverify.errors import UnsupportedError
from sverify.profiles import PLUGIN_API, Lifted, ProfilePlugin, SQLFrontEnd
from sverify_duckdb import PLUGIN as DUCKDB
from sverify_duckdb import DuckDBRuntime

#: `sverify.profiles.PLUGIN_API` in the release this package is built against.
BUILT_FOR = 18

if PLUGIN_API != BUILT_FOR:
    raise ImportError("sverify-toysql needs the sverify it was built for")

#: The engine's version, the one its Lean table states (`ToyEngine.lean`).
VERSION = "0.1.0"

#: The checker over the built-in engines and `toysql`, beside this module:
#: the Outside engine workflow copies it here.
CHECKER = Path(__file__).with_name("toysql-check")


class Toysql(DuckDB):
    """Toy SQL: DuckDB's syntax, with a `/` of integers that truncates."""


#: The constructs Toy SQL reads, by SQLGlot node: names, literals, logic,
#: comparisons and integer `+`, `-` and `*`, each as DuckDB computes it.
READS = (
    exp.Select, exp.From, exp.Where, exp.Table, exp.TableAlias, exp.Alias,
    exp.Identifier, exp.Column, exp.Star, exp.Paren, exp.Literal, exp.Null,
    exp.Boolean, exp.And, exp.Or, exp.Not, exp.Is, exp.EQ, exp.NEQ, exp.LT,
    exp.LTE, exp.GT, exp.GTE, exp.Add, exp.Sub, exp.Mul, exp.Neg,
)  # fmt: skip


def lift_toysql(query: str, schemas: Mapping[str, Any], semantics: str) -> Lifted:
    """Toy SQL `query` lifted to a plan over the Ibis schemas `schemas`.

    Every construct it reads means in Toy SQL what it means in DuckDB's SQL,
    so DuckDB's front-end lifts the text: under `"toysql"` as DuckDB computes
    it, the engine Toy SQL runs on, and under `"portable"` as the reference
    does. Off the list, `/` among them, it refuses.
    """
    tree = sqlglot.parse_one(query, read="toysql")
    for node in tree.walk():
        if not isinstance(node, READS):
            raise UnsupportedError(f"Toy SQL does not read {node.sql('toysql')!r} yet")
    duckdb_sql = profiles.plugins()["duckdb"].sql
    assert duckdb_sql is not None
    reading = {"toysql": "duckdb", "portable": "portable"}.get(semantics)
    if reading is None:
        raise ValueError(
            f"Toy SQL reads semantics 'toysql' or 'portable', not {semantics!r}"
        )
    return duckdb_sql.lift(tree.sql("duckdb"), schemas, reading)


class ToysqlRuntime(DuckDBRuntime):
    """DuckDB's runtime, at Toy SQL's version."""

    version = staticmethod(lambda: VERSION)


PLUGIN = ProfilePlugin(
    "toysql",
    title="Toy SQL",
    # DuckDB's profile, so its settings and refusals hold here too: Toy SQL
    # runs on DuckDB (#4277). Only the checker, the version and the
    # translation are Toy SQL's own.
    profile=replace(
        DUCKDB.profile,
        checker=CHECKER,
        versions=(VERSION,),
        translation="DuckDB's lowering and SQL writer: Toy SQL runs on DuckDB",
    ),
    sql=SQLFrontEnd("toysql", lift_toysql, assumes="Toy SQL 1.0"),
    runtime=ToysqlRuntime,
)
