"""What the coverage cases share: the tables they read and how a case is
written."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import ibis
import ibis.expr.operations as ops
import ibis.expr.types as ir

Status = Literal["verified", "rejected", "upstream"]

T = ibis.table(
    {
        "id": "int64",
        "name": "string",
        "amount": "float64",
        "qty": "int64",
        "ts": "timestamp",
        "flag": "boolean",
    },
    name="t",
)
U = ibis.table({"name": "string", "region": "string"}, name="u")
L = ibis.table({"k": "int64", "xs": "array<int64>"}, name="l")
t, u, ls = T, U, L
#: A date constant.
DAY0 = ibis.literal(dt.date(1970, 1, 5))
#: Every table the cases read.
TABLES = (T, U, L)
#: A memtable: its rows are part of the plan.
M = ibis.memtable(
    {"name": ["ada", "bob", None], "score": [1, None, 3]},
    schema={"name": "string", "score": "int64"},
)


def sql_view(table: ir.Table, query: str) -> ir.Table:
    """`table.alias("v").sql(query)` without a backend: `Table.sql` needs one
    to infer the schema, which sverify's lift does here. (Ibis 12's DuckDB
    backend cannot: it calls a method DuckDB 2 no longer has.)"""
    from sverify.ibis_substrait import sql_view_schema

    parent: Any = table.alias("v").op()
    schema = sql_view_schema(parent, query)
    return ops.SQLStringView(parent=parent, query=query, schema=schema).to_expr()


class _Tables:
    """The schemas of `t` and `u`, as a backend gives them to `Backend.sql`."""

    def get_schema(self, name: str) -> ibis.Schema:
        return {"t": T, "u": U}[name].schema()


def sql_query(query: str, schema: dict[str, str]) -> ir.Table:
    """`backend.sql(query)` over `t` and `u`."""
    return ops.SQLQueryResult(query, ibis.schema(schema), _Tables()).to_expr()


def exists(table: ir.Table) -> ir.BooleanValue:
    """`EXISTS (table)`; Ibis builds it only from a correlated `.any()`."""
    rel: Any = table.op()
    return ops.ExistsSubquery(rel).to_expr()


@dataclass(frozen=True)
class Case:
    area: str
    label: str
    build: Callable[[], ir.Table]
    expected: Status


def case(area: str, label: str, expected: Status, build: Callable[[], ir.Table]) -> Case:
    return Case(area, label, build, expected)


V, R, X = "verified", "rejected", "upstream"

#: Why engines refuse verified cases (`REFUSED`), as patterns of the reason.
#: These are what cannot be expressed there:
#:
#: * `lt` on strings is undefined in the model (`BinFn.apply` has no case for
#:   it, so it is NULL, where SQL compares), so no engine may run it.
#: * A `SUM` or `AVG` of doubles needs no order (D25): every engine runs it
#:   natively, within the plan's bound. FETCH and windows over a named table run
#:   on Snowflake and Spark with ties open (`to_sql`'s `rows` follows the engine).
#: * Spark has no TIME type before 4.1.
#: A cast of a string column: DuckDB's black box (#806), refused on Polars and Spark by
#: design (ruling 373); a constant string folds and runs everywhere.
STRING_CASTS = {
    "polars": "which Polars does not share; it runs on DuckDB",
    "snowflake": "which Snowflake does not share; it runs on DuckDB",
    "spark": "which Spark does not share; it runs on DuckDB",
}
#: Snowflake has no lists yet; DuckDB, Polars and Spark have (#94).
NO_LISTS_SNOWFLAKE = {"snowflake": "see the open coverage issues"}
