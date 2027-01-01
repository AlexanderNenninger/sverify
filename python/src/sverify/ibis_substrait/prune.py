"""Columns a plan never mentions are not written (#1484, #1485 item 22).

Part of the Ibis producer (`sverify.ibis_substrait`). A column of a type that
blocks a read (a struct, which the SQL writers have no form for, or a
zoned timestamp, an unsigned integer: `plan_json.type_json` refuses them)
fails every plan over its table, and an opaque one (a binary or a `map`, D67)
can only be carried. Dropped from the read when no
part of the query mentions it, it blocks nothing; a query that does mention
it reaches the refusal, which names the column.

A column is mentioned where an expression reads it or the plan outputs it. A
verification makes several plans over one table (the transformation and each
condition) and the checker wants one schema for the table, so `mentioning`
sets the names of all of them, and each plan drops the same columns.
"""

from __future__ import annotations

import contextlib
import functools
from collections.abc import Collection, Iterator, Mapping
from contextvars import ContextVar
from typing import Any

import ibis
import ibis.expr.operations as ops
import ibis.expr.types as ir

from sverify._plan_read import holds_opaque, holds_struct
from sverify._plugins import SQL_DIALECT
from sverify.ibis_substrait.sql_step import SQLModel
from sverify.plan_json import Unsupported, type_json

EVERYTHING = "*"
"""In a set of mentioned names: every column is mentioned (a plan that carries
columns unnamed, `SELECT *`)."""

_MENTIONED: ContextVar[frozenset[str] | None] = ContextVar("mentioned", default=None)

#: The relations whose columns are mentioned by name where they are used.
#: Others (`distinct`, set operations, …) carry all their input's columns.
_NAMED = (
    ops.UnboundTable,
    ops.DatabaseTable,
    ops.Filter,
    ops.Sort,
    ops.Limit,
    ops.Project,
    ops.Aggregate,
    ops.JoinChain,
    ops.JoinLink,
    ops.JoinReference,
)


def _carried(dtype: Any) -> bool:
    """Whether a plan can carry a column of this type but not read it (D67)."""
    try:
        t = type_json(dtype)
        return holds_opaque(t) and not holds_struct(t)
    except Unsupported:
        return False


def blocks(dtype: Any) -> bool:
    """Whether a column of this type fails the plans that write it."""
    try:
        t = type_json(dtype)
    except Unsupported:
        return True
    # A struct, also one in a list, has no SQL form. An opaque column blocks nothing, but
    # an engine's loader may hold no type for it: one no part of the query mentions is
    # left out as well.
    return holds_struct(t) or holds_opaque(t)


def mentions(expr: ir.Table) -> frozenset[str] | None:
    """The column names `expr` reads or outputs, or None where it has a
    relation that carries columns unnamed."""
    root: Any = expr.op()
    if not all(isinstance(r, (*_NAMED, SQLModel)) for r in root.find(ops.Relation)):
        return None
    tables: Any = root.find((ops.UnboundTable, ops.DatabaseTable))
    schemas = {i: t.schema for i, t in enumerate(tables)}
    steps = [step_mentions(m.query, m.dialect or SQL_DIALECT, schemas) for m in root.find(SQLModel)]
    if None in steps:
        return None
    # A table's nunique() reads every column of its input (#4336).
    rows = root.find(ops.CountDistinctStar)
    return (
        frozenset(f.name for f in root.find(ops.Field))
        | frozenset(root.schema.names)
        | frozenset(c for cd in rows for c in cd.arg.schema.names)
    ).union(*(s for s in steps if s))


#: The relations that hand on a column by its name, or a renamed one as a `Field` of `values`.
_HANDS_ON = (*_NAMED, SQLModel, ops.InMemoryTable, ops.DropColumns, ops.SelfReference)


def computes_with(expr: ir.Table, outputs: Collection[str]) -> frozenset[str] | None:
    """The column names that `expr` reads to compute, compare, group or sort, or to give one of
    its `outputs`: `mentions` without the columns that are only selected or renamed. None
    where a relation reads every column, as `distinct` does, or may. A step in SQL counts as
    computing with every column it mentions."""
    root: Any = expr.op()
    for r in root.find(ops.Relation):
        if not (isinstance(r, _HANDS_ON) or (isinstance(r, ops.Union) and not r.distinct)):
            return None
    nodes: Any = root.find(ops.Node)
    names = set(outputs)
    handed: set[tuple[str, str]] = set()
    for node in nodes:
        if isinstance(node, ops.Project | ops.JoinChain):
            handed |= {(c, v.name) for c, v in node.values.items() if isinstance(v, ops.Field)}
        elif isinstance(node, SQLModel):
            step = sql_mentions(node.query, node.dialect or SQL_DIALECT)
            if step is None:
                return None
            # SQL reads a name in any case.
            folded = {n.casefold() for n in step}
            inputs: Any = node.inputs
            names |= {c for r in inputs for c in r.schema.names if c.casefold() in folded}
        elif isinstance(node, ops.CountDistinctStar):
            counted: Any = node.arg
            names |= set(counted.schema.names)
        elif not isinstance(node, ops.Field):
            names |= {c.name for c in node.__children__ if isinstance(c, ops.Field)}
            if isinstance(node, ops.Subquery):
                inner: Any = node.rel
                names |= set(inner.schema.names)
    while more := {c for name, c in handed if name in names} - names:
        names |= more
    return frozenset(names)


@functools.lru_cache(maxsize=256)
def sql_mentions(sql: str, dialect: str = SQL_DIALECT) -> frozenset[str] | None:
    """The column names a query in `dialect` mentions, or None where it does not parse,
    SQLGlot doesn't know the dialect (an engine package may read it by other means), or it
    may read a column it doesn't name (#6382): a `*` (other than a `count(*)`), a column
    list of a table or join (`z r(x, y)` names by position) or a `NATURAL JOIN` (its keys)."""
    import sqlglot
    from sqlglot import exp

    try:
        tree = sqlglot.parse_one(sql, read=sqlglot.Dialect.get_or_raise(dialect))
    except (sqlglot.errors.SqlglotError, ValueError):
        return None
    names = set()
    for node in tree.find_all(exp.Identifier, exp.Star, exp.TableAlias, exp.Join):
        if isinstance(node, exp.Identifier):
            names.add(node.name)
        elif isinstance(node, exp.Star):
            if not isinstance(node.parent, exp.Count):
                return None
        elif isinstance(node, exp.TableAlias):
            if node.columns and _over_a_table(node.parent):
                return None
        elif node.method == "NATURAL":
            return None
    return frozenset(names)


def step_mentions(
    sql: str, dialect: str, schemas: Mapping[Any, ibis.Schema]
) -> frozenset[str] | None:
    """The columns of `schemas` a `sverify.sql` step keeps: those its SQL mentions (#6516),
    and every opaque one, since the digest of a result stored before is of a plan that
    holds them."""
    names = sql_mentions(sql, dialect)
    if names is None:
        return None
    return names | {c for s in schemas.values() for c, d in s.items() if _carried(d)}


def _over_a_table(aliased: Any) -> bool:
    """Whether what a column list names holds a table, whose columns the query needn't
    write: a table, or a join in parentheses, but no query or table function."""
    from sqlglot import exp

    if isinstance(aliased, exp.Table):
        return isinstance(aliased.this, exp.Identifier)
    if not isinstance(aliased, exp.Subquery):
        return False
    inner = aliased.this
    while isinstance(inner, exp.Subquery) and not inner.args.get("joins"):
        inner = inner.this
    return isinstance(inner, exp.Subquery) or not isinstance(inner, exp.Query)


@contextlib.contextmanager
def mentioning(names: Collection[str]) -> Iterator[None]:
    """Within, every plan keeps the columns called one of `names`, besides the
    ones it mentions itself (`prune_unmentioned`; `EVERYTHING` keeps them all)."""
    token = _MENTIONED.set((_MENTIONED.get() or frozenset()) | frozenset(names))
    try:
        yield
    finally:
        _MENTIONED.reset(token)


def mentioned() -> frozenset[str] | None:
    """The names of the verification being written (`mentioning`), if any."""
    return _MENTIONED.get()


def _kept(schema: ibis.Schema, names: Collection[str]) -> dict[str, Any]:
    """The columns of `schema` that block nothing or are called one of `names`.
    SQL reads a name in any case, so `U` keeps `u`: without it, a subquery's
    `U` would read a column `u` of the query around it (#6382)."""
    folded = {n.casefold() for n in names}
    return {c: d for c, d in schema.items() if c.casefold() in folded or not blocks(d)}


def drop_unmentioned(
    schemas: Mapping[str, ibis.Schema], names: Collection[str] | None
) -> dict[str, ibis.Schema]:
    """`schemas` without the blocking columns not in `names` (all kept for
    None or `EVERYTHING`)."""
    if names is None or EVERYTHING in names:
        return dict(schemas)
    return {t: ibis.schema(_kept(s, names)) for t, s in schemas.items()}


def narrowed(expr: ir.Table) -> ir.Table:
    """`expr` without the blocking columns no plan of this verification
    mentions: the input of an operator, planned on its own, outputs every
    column it has (`mentions` counts an output), so it is cut to the names of
    the whole view first."""
    names = _MENTIONED.get()
    if names is None or EVERYTHING in names:
        return expr
    kept = _kept(expr.schema(), names)
    return expr.select(*kept) if len(kept) < len(expr.columns) else expr


def prune_unmentioned(expr: ir.Table) -> ir.Table:
    """`expr` with the blocking columns of its tables that no plan of this
    verification mentions dropped from them."""
    own = mentions(expr)
    if own is None:
        return expr
    names = own | (_MENTIONED.get() or frozenset())
    if EVERYTHING in names:
        return expr
    swaps: dict[Any, Any] = {}
    tables: Any = expr.op().find((ops.UnboundTable, ops.DatabaseTable))
    for table in tables:
        kept = drop_unmentioned({"": table.schema}, names)[""]
        if kept.names != table.schema.names:
            swaps[table] = table.copy(schema=kept)
    return expr.op().replace(swaps).to_expr() if swaps else expr
