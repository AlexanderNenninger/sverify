"""The context source (D80): `CURRENT_TIMESTAMP` and `CURRENT_DATE` as the
columns `now` and `today` of a one-row input, `sverify_context`.

The reference has no clock. A query that reads one of these functions reads
the context instead, an input like any other, so every theorem holds for
every binding. `verify` supplies the input with the empty key `unique()`, at
most one row, and with at least one row (`min_rows`, ruling 391), so exactly
one: the plan's keys and row counts hold through it, and a scalar subquery
over it is never NULL. Its columns are non-null (`schema`). A run binds it
once, as literals, and the report shows the binding.
"""

from __future__ import annotations

import datetime as dt
import functools
from collections.abc import Mapping, Sequence
from typing import Any

import ibis
import ibis.expr.operations as ops
import ibis.expr.types as ir
import pyarrow as pa
import sqlglot as sg

from sverify import _engines
from sverify.ibis_substrait._base import _OP_LABELS, _REFUSED
from sverify.ibis_substrait._constructs import op_construct
from sverify.plan_json import ProducerUnsupported
from sverify.profiles import SQL_DIALECT, sql_front_end
from sverify.sql_lift._base import CONTEXT, CONTEXT_WORDS, context_column, context_schema

__all__ = ["CONTEXT", "RECOMPUTES", "bind", "of_ibis", "of_sql", "schema"]

#: Why a view that reads the context is recomputed on every refresh (#742).
RECOMPUTES = "it reads CURRENT_TIMESTAMP or CURRENT_DATE, which change every run"


def schema(columns: Mapping[str, Any]) -> ibis.Schema:
    """The context's schema from its columns' types, each non-null: a run binds
    every column to a value (`bind`), and the engines' facts give one value per
    query (ruling 391, M5). The lift declares the same (`context_schema`)."""
    return context_schema(columns)


def of_sql(
    query: str, semantics: str = "portable", dialect: str = SQL_DIALECT
) -> ibis.Schema | None:
    """The context's schema where the SQL `query` of `dialect` reads it, else
    None (and None where it does not parse: the lift says why). A query that
    names none of the context's functions is not parsed."""
    if not CONTEXT_WORDS.search(query):
        return None
    try:
        tree = sg.parse_one(query, read=sql_front_end(dialect)[1].read)
    except sg.errors.ParseError:
        return None
    if not any(context_column(n) for n in tree.walk()):
        return None
    found = _types(dialect, semantics)
    return None if found is None else schema(dict(found))


#: A query that reads both of the context's columns.
_READS_BOTH = "SELECT CURRENT_TIMESTAMP AS now, CURRENT_DATE AS today"


@functools.cache
def _types(dialect: str, semantics: str) -> Mapping[str, Any] | None:
    """The types of the context's columns in `dialect`'s SQL: a fact of the
    front-end, which its lift carries (`Lifted.context`, D80)."""
    try:
        return sql_front_end(dialect)[1].lift(_READS_BOTH, {}, semantics).context
    except ValueError:  # a dialect whose SQL reads no context
        return None


def of_ibis(expr: ir.Table, semantics: str) -> tuple[ir.Table, ibis.Schema | None]:
    """`expr` with `ibis.now()` and `ibis.today()` read from the context, and
    the context's schema where it or a SQL step of it (`sverify.sql`) reads
    the context, else None. `ibis.now()` and `ibis.today()` stay as they are
    under a `semantics`, or with tables of a backend, whose engine has no
    fact for them (`Profile.context_fact`): the producer then refuses
    them, as before. Where the engine's plugin sets `context_refused` (Polars)
    it refuses them itself, citing the engine fact.

    Ibis writes `now()` as a `timestamp` without a zone (DuckDB's
    `CAST(CURRENT_TIMESTAMP AS TIMESTAMP)`, Spark's `CURRENT_TIMESTAMP()` read
    in sverify's UTC session), so the context's `now` has Ibis's type (D74),
    under the same engine facts as the SQL.

    Raises:
        Unsupported: The expression reads the context at two types: from SQL
            and from Ibis, or from SQL of two dialects.
        ProducerUnsupported: `expr` reads either under the semantics of an engine
            whose plugin sets `context_refused` (Polars), or from tables bound to it.
    """
    from sverify.ibis_substrait.relations import SQLModel

    # One walk of the expression: most read neither, and every plan asks.
    reads = expr.op().find((SQLModel, ops.TimestampNow, ops.DateNow))
    if not reads:
        return expr, None
    sql = _of_sql_steps([op for op in reads if isinstance(op, SQLModel)])
    found = [op for op in reads if not isinstance(op, SQLModel)]
    if not found:
        return expr, sql
    backend = _backend(expr)
    if fact := _engines.CONTEXT_REFUSED.get(semantics) or (
        backend and _engines.CONTEXT_REFUSED.get(backend)
    ):
        _refuse_per_call(found[0], fact)
    # The reference reads it too (`portable`); an engine only with its fact.
    if semantics not in (*_engines.CONTEXT, "portable"):
        return expr, sql
    if backend not in (None, *_engines.CONTEXT_BACKENDS):
        return expr, sql
    found_schema = schema({"now": ops.TimestampNow().dtype, "today": ops.DateNow().dtype})
    if sql is not None:
        _same(sql, found_schema)
    ctx = ibis.table(found_schema, name=CONTEXT)
    # `max` of the column, an aggregate without groups, which the checker
    # knows has one row, as the SQL lift reads it (`sql_lift._base._from_context`).
    mapping = {
        ops.TimestampNow(): ctx.aggregate(now=ctx.now.max()).now.as_scalar().op(),
        ops.DateNow(): ctx.aggregate(today=ctx.today.max()).today.as_scalar().op(),
    }
    return expr.op().replace(mapping).to_expr(), found_schema


def _refuse_per_call(op: Any, fact: str) -> None:
    """Refuse `ibis.now()` or `ibis.today()` where the engine's Ibis backend
    gives each call a value of its own (`Profile.context_refused`), with
    the producer's reason and the engine fact: one query can read several
    values where the context holds one.

    Raises:
        ProducerUnsupported: always.
    """
    name = type(op).__name__
    raise ProducerUnsupported(
        f"{_OP_LABELS[name]} is not supported: {_REFUSED[name]}",
        "the engine's Ibis backend gives each call in a query a value of its own "
        f"(engine fact {fact})",
        construct=op_construct(op),
    )


def _of_sql_steps(steps: Sequence[Any]) -> ibis.Schema | None:
    """The context's schema where one of the SQL steps `steps` (`sverify.sql`)
    reads it, from its lift (`Lifted.context`), else None. The step's lift
    reads the context only in a dialect with its engine fact, and refuses it
    in the others."""
    from sverify.ibis_substrait.relations import _lift

    found: ibis.Schema | None = None
    for op in steps:
        if not CONTEXT_WORDS.search(op.query):
            continue
        tables = {n: i.schema for n, i in zip(op.names, op.inputs, strict=True)}
        lifted = _lift(op.query, tables, op.semantics or "portable", op.dialect or "duckdb")
        context = getattr(lifted, "context", None)
        if context is None:
            continue
        step = schema(dict(context))
        if found is not None:
            _same(found, step)
        found = step
    return found


def _same(a: ibis.Schema, b: ibis.Schema) -> None:
    """Refuse two readings of the context at different types: its one input
    has one type per column."""
    for name in a.keys() & b.keys():
        if a[name] != b[name]:
            from sverify.plan_json import Unsupported

            raise Unsupported(
                f"{CONTEXT}.{name} is read as {a[name]} and as {b[name]}: the steps read "
                "CURRENT_TIMESTAMP or CURRENT_DATE at two types, and the context is one "
                "input; write the steps that read it in one dialect"
            )


def _backend(expr: ir.Table) -> str | None:
    """The name of the backend `expr`'s tables are bound to, else None."""
    try:
        return expr._find_backend().name
    except Exception:  # noqa: BLE001 - unbound tables: no backend
        return None


def bind(schema: pa.Schema, at: dt.datetime | None = None) -> pa.Table:
    """The context's one row for a run: the instant `at` (now, in UTC, by
    default) and its UTC date, of the types `schema` gives (D80). A
    `timestamp` without a zone is the UTC wall clock. Any binding is sound,
    since every theorem holds for every binding; this one is reproducible
    from the report, which shows it."""
    at = (at or dt.datetime.now(dt.UTC)).astimezone(dt.UTC)
    values: dict[str, Any] = {"now": at, "today": at.date()}
    columns = []
    for f in schema:
        v = values[f.name]
        if pa.types.is_timestamp(f.type) and f.type.tz is None:
            v = at.replace(tzinfo=None)
        columns.append(pa.array([v], type=f.type))
    return pa.Table.from_arrays(columns, schema=schema)
