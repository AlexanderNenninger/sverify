"""The context source (D80): `CURRENT_TIMESTAMP` and `CURRENT_DATE` as the
columns `now` and `today` of a one-row input, `sverify_context`, and each
`ibis.param` that `verify` leaves unbound as a column of its own (ruling 434).

The reference has no clock. A query that reads one of these functions reads
the context instead, an input like any other, so every theorem holds for
every binding. `verify` supplies the input with the empty key `unique()`, at
most one row, and with at least one row (`min_rows`, ruling 391), so exactly
one: the plan's keys and row counts hold through it. The clock's columns are
non-null, a parameter's has its type's nullability (`schema`). A run binds it
once, as literals, and the report shows the binding: the clock's from the
time of the run, a parameter's from the caller (`Report.run(params=...)`).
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
from sverify.ibis_substrait._base import _REFUSED
from sverify.ibis_substrait._constructs import op_construct, op_label
from sverify.plan_json import ProducerUnsupported, Unsupported
from sverify.profiles import SQL_DIALECT, sql_front_end
from sverify.sql_lift._base import CONTEXT, CONTEXT_WORDS, context_column, context_schema

__all__ = [
    "CONTEXT",
    "ON_PARAMETER",
    "RECOMPUTES",
    "bind",
    "column_types",
    "of_ibis",
    "of_sql",
    "schema",
    "where",
]

#: Why a view that reads the context is recomputed on every refresh (#742).
RECOMPUTES = "it reads CURRENT_TIMESTAMP or CURRENT_DATE, which change every run"


#: The clock's columns, which the engines' facts gate (ruling 386, K4).
CLOCK = ("now", "today")


def schema(columns: Mapping[str, Any]) -> ibis.Schema:
    """The context's schema from its columns' types. The clock's are non-null:
    the engines' facts give one value per query (ruling 391, M5), and the lift
    declares the same (`context_schema`). A parameter's column keeps its type's
    nullability: `ibis.param("int64")` may be NULL (ruling 434, N1)."""
    clock = context_schema({c: t for c, t in columns.items() if c in CLOCK})
    return ibis.schema({c: clock[c] if c in clock else ibis.dtype(t) for c, t in columns.items()})


def _made(p: ops.ScalarParameter) -> int:
    """When `p` was made: Ibis numbers its parameters in that order."""
    return p.counter  # pyrefly: ignore[bad-return]


def _parameters(found: Sequence[Any], first: int) -> dict[Any, str]:
    """The `ibis.param`s among `found`, each with its column in the context,
    `param{k}` numbered from `first` in the order the parameters were made:
    the name a report shows the parameter by (`param1 (int64) = 5`), never
    `now` or `today` (ruling 434, B7)."""
    params = [p for p in found if isinstance(p, ops.ScalarParameter)]
    params.sort(key=_made)
    return {p: f"param{k}" for k, p in enumerate(params, first)}


def column_types(schemas: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    """The types a counterexample shows the context's parameters with, by
    table: `{"sverify_context": {"param1": "int64"}}`, or none."""
    ctx = schemas.get(CONTEXT)
    if ctx is None:
        return {}
    return {CONTEXT: {c: str(t) for c, t in ctx.items() if c not in CLOCK}}


def shown(name: str, dtype: Any, value: Any = None, *, bound: bool = True) -> str:
    """A parameter as a report shows it, bound (`param1 (int64) = 5`) or not
    (`param1 (int64)`): one rendering everywhere (ruling 434, B5)."""
    return f"{name} ({dtype})" + (f" = {value!r}" if bound else "")


#: What a needed condition on a parameter says: no `requires` states one yet,
#: and a report never asks for a line `verify` refuses (ruling 434, C8).
ON_PARAMETER = (
    "on a parameter, which no requires states yet: bind it at verify (params=), or take "
    "on_inferred='warn', which checks it on each run's binding"
)


def where(table: str, conditions: str) -> str:
    """Where the `conditions` a report suggests for `table` go: its
    `requires`, or, on the context, the fixes `ON_PARAMETER` names."""
    if table == CONTEXT:
        return f"{conditions} {ON_PARAMETER}"
    return f"{conditions} in the requires of {table!r}"


#: The types a parameter's column may have: those whose one-row read (`max`
#: of the column, `_read`) the producer and the checker take (ruling 434, E6).
def _readable(t: Any) -> bool:
    return (
        t.is_integer()
        or t.is_floating()
        or t.is_decimal()
        or t.is_string()
        or t.is_boolean()
        or t.is_date()
        or (t.is_timestamp() and t.timezone is None)
    )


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


def of_ibis(
    expr: ir.Table, semantics: str, first: int | None = 1
) -> tuple[ir.Table, ibis.Schema | None, dict[Any, str]]:
    """`expr` with `ibis.now()`, `ibis.today()` and each `ibis.param` read from
    the context; the context's schema where it or a SQL step of it
    (`sverify.sql`) reads the context, else None; and each parameter with its
    column, numbered from `first` (`_parameters`). With `first=None` the
    parameters stay as they are, and the producer refuses them (a plan run
    without a report to bind them).

    A parameter is bound by the caller, so no engine fact gates it: it reads
    the context on every engine and under every `semantics` (ruling 434, E1).
    `ibis.now()` and `ibis.today()` stay as they are under a `semantics`, or
    with tables of a backend, whose engine has no fact for them
    (`Profile.context_fact`): the producer then refuses them, as before.
    Where the engine's plugin sets `context_refused` (Polars) it refuses them
    itself, citing the engine fact.

    Ibis writes `now()` as a `timestamp` without a zone (DuckDB's
    `CAST(CURRENT_TIMESTAMP AS TIMESTAMP)`, Spark's `CURRENT_TIMESTAMP()` read
    in sverify's UTC session), so the context's `now` has Ibis's type (D74),
    under the same engine facts as the SQL.

    Raises:
        Unsupported: The expression reads the context at two types: from SQL
            and from Ibis, or from SQL of two dialects; or it reads a
            parameter beside a SQL step that reads the context.
        ProducerUnsupported: `expr` reads `now()` or `today()` under the
            semantics of an engine whose plugin sets `context_refused`
            (Polars), or from tables bound to it; or a parameter of a type
            the context cannot hold.
    """
    from sverify.ibis_substrait.relations import SQLModel

    # One walk of the expression: most read none, and every plan asks.
    wanted = (SQLModel, ops.TimestampNow, ops.DateNow)
    reads = expr.op().find(wanted if first is None else (*wanted, ops.ScalarParameter))
    if not reads:
        return expr, None, {}
    sql = _of_sql_steps([op for op in reads if isinstance(op, SQLModel)])
    columns: dict[str, Any] = {}
    if found := [op for op in reads if isinstance(op, ops.TimestampNow | ops.DateNow)]:
        columns = _clock(expr, found, semantics)
    params = {} if first is None else _parameters(reads, first)
    for p, name in params.items():
        if not _readable(p.dtype):
            raise ProducerUnsupported(
                f"ibis.param({p.dtype}) is not supported unbound: the context, where an unbound "
                "parameter is read from, holds integers, floats, decimals, strings, booleans, "
                "dates and timestamps without a time zone",
                "bind it: pass params={param: value} to verify",
                construct="param",
            )
        columns[name] = p.dtype
    if not columns:
        return expr, sql, {}
    if params and sql is not None:
        raise Unsupported(
            "an unbound ibis.param beside a sverify.sql step that reads CURRENT_TIMESTAMP or "
            "CURRENT_DATE is not supported yet: both are read from the context, one input; "
            "bind the parameter: pass params={param: value} to verify",
            issue=354,
        )
    found_schema = schema(columns)
    if sql is not None:
        _same(sql, found_schema)
    ctx = ibis.table(found_schema, name=CONTEXT)
    mapping = {
        op: _read(ctx, name)
        for op, name in [
            *((op, "now") for op in [ops.TimestampNow()] if "now" in columns),
            *((op, "today") for op in [ops.DateNow()] if "today" in columns),
            *params.items(),
        ]
    }
    return expr.op().replace(mapping).to_expr(), found_schema, params


def _read(ctx: ir.Table, column: str) -> Any:
    """The one value of the context's `column`: `max` of the column, an
    aggregate without groups, which the checker knows has one row, as the
    SQL lift reads it (`sql_lift._base._from_context`). Over the one row it
    is the row's value, NULL included."""
    return ctx.aggregate([ctx[column].max().name(column)])[column].as_scalar().op()


def _clock(expr: ir.Table, found: Sequence[Any], semantics: str) -> dict[str, Any]:
    """The clock's columns where `expr` reads `ibis.now()` or `ibis.today()`
    (`found`) under `semantics`, else none: the engine's fact gates them
    (ruling 386, K4).

    Raises:
        ProducerUnsupported: The engine's plugin sets `context_refused`.
    """
    backend = _backend(expr)
    if fact := _engines.CONTEXT_REFUSED.get(semantics) or (
        backend and _engines.CONTEXT_REFUSED.get(backend)
    ):
        _refuse_per_call(found[0], fact)
    # The reference reads it too (`portable`); an engine only with its fact.
    if semantics not in (*_engines.CONTEXT, "portable"):
        return {}
    if backend not in (None, *_engines.CONTEXT_BACKENDS):
        return {}
    return {"now": ops.TimestampNow().dtype, "today": ops.DateNow().dtype}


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
        f"{op_label(name)} is not supported: {_REFUSED[name]}",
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
        lifted = _lift(op.query, tables, op.semantics or "portable", op.dialect or SQL_DIALECT)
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


def bind(
    schema: pa.Schema, at: dt.datetime | None = None, params: Mapping[str, Any] | None = None
) -> pa.Table:
    """The context's one row for a run: the instant `at` (now, in UTC, by
    default) and its UTC date, of the types `schema` gives (D80), and each
    parameter's value from `params`, by column. A `timestamp` without a zone
    is the UTC wall clock. Any binding is sound, since every theorem holds
    for every binding; this one is reproducible from the report, which shows
    it."""
    at = (at or dt.datetime.now(dt.UTC)).astimezone(dt.UTC)
    values: dict[str, Any] = {"now": at, "today": at.date(), **(params or {})}
    columns = []
    for f in schema:
        v = values[f.name]
        if f.name == "now" and pa.types.is_timestamp(f.type) and f.type.tz is None:
            v = at.replace(tzinfo=None)
        columns.append(pa.array([v], type=f.type))
    return pa.Table.from_arrays(columns, schema=schema)
