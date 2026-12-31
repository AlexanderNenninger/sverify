"""Toy SQL's dialect: its SQLGlot class and the lift of its text to a plan."""

from collections.abc import Mapping
from typing import Any

import sqlglot
import sqlglot.expressions as exp
from sqlglot.dialects.duckdb import DuckDB
from sverify import engines
from sverify.engines import Lifted
from sverify.errors import UnsupportedError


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
    does. It refuses every construct that `READS` doesn't list, `/` among them.
    """
    tree = sqlglot.parse_one(query, read="toysql")
    for node in tree.walk():
        if not isinstance(node, READS):
            raise UnsupportedError(
                f"Toy SQL does not read {node.sql('toysql')!r} yet; it reads names, "
                "literals, logic, comparisons and integer +, - and *"
            )
    reading = {"toysql": "duckdb", "portable": "portable"}.get(semantics)
    if reading is None:
        raise ValueError(f"Toy SQL reads semantics 'toysql' or 'portable', not {semantics!r}")
    duckdb_sql = engines.plugins()["duckdb"].sql
    assert duckdb_sql is not None
    return duckdb_sql.lift(tree.sql("duckdb"), schemas, reading)
