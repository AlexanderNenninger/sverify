"""The context source (D80): `CURRENT_TIMESTAMP` and `CURRENT_DATE` as the
columns `now` and `today` of a one-row input, `sverify_context`, and each
`ibis.param` that `verify` leaves unbound as a column of its own (ruling 434).

The portable semantics has no clock. A query that reads one of these functions reads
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
import re
from collections.abc import Mapping, Sequence
from typing import Any

import ibis
import ibis.expr.operations as ops
import ibis.expr.types as ir
import pyarrow as pa
import sqlglot as sg
from ibis.common.deferred import Deferred

from sverify import _checker, _engines, _plugins
from sverify._plugins import SQL_DIALECT, lift_sql, sql_front_end
from sverify.ibis_substrait._base import _REFUSED
from sverify.ibis_substrait._constructs import op_construct, op_label
from sverify.ibis_substrait.numbers import exact_text
from sverify.plan_json import ProducerUnsupported, Unsupported
from sverify.sql_lift.surface import CONTEXT, CONTEXT_WORDS, context_column, context_schema

__all__ = [
    "CLOCK_RANGE",
    "CONTEXT",
    "ClockRange",
    "ON_PARAMETER",
    "RECOMPUTES",
    "Stated",
    "bind",
    "clock_ranges",
    "column_types",
    "keyed",
    "refuse_reads",
    "of_ibis",
    "of_sql",
    "schema",
    "stated",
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


#: The other fixes for a needed condition on a parameter.
ON_PARAMETER = "or bind it at verify (params=), or take on_inferred='warn'"
#: A need on the clock: no contract can state a condition on `now` or `today`
#: yet (K7), so the text names the fixes that exist (ruling 436, V1).
ON_CLOCK = (
    "no contract can state a condition on CURRENT_TIMESTAMP or CURRENT_DATE yet; "
    "rewrite so no value of the clock needs it, or take on_inferred='warn'"
)


def where(table: str, conditions: str) -> str:
    """Where the `conditions` a report suggests for `table` go: its
    `requires`, or, on the context, the `requires` keyed by each parameter
    they read, where `_` is the parameter (ruling 434, C1 and C6):
    `_.param1 < 10` becomes `requires={param1: [_ < 10]}`. A condition that
    reads the clock, or no parameter, is on the clock, which no contract can
    state yet (K7, ruling 436 V1): its text names the fixes that exist
    instead, after the parameters' form where the others have one."""
    if table != CONTEXT:
        return f"{conditions} in the requires of {table!r}"
    by: dict[str, list[str]] = {}
    clock = False
    for c in re.findall(r"`([^`]*)`", conditions) or [conditions]:
        names = list(dict.fromkeys(re.findall(r"\b_\.(param\d+)\b", c)))
        # A condition that reads the clock is not statable, even beside a
        # parameter (K7: statable when it reads parameters only).
        if not names or re.search(rf"\b_\.({'|'.join(CLOCK)})\b", c):
            clock = True
            continue
        if len(names) == 1:
            by.setdefault(names[0], []).append(re.sub(rf"\b_\.{names[0]}\b", "_", c))
        else:  # several parameters: each by its own name
            by.setdefault(names[0], []).append(re.sub(r"\b_\.", "", c))
    if not by:
        return ON_CLOCK
    entries = ", ".join(f"{n}: [{', '.join(cs)}]" for n, cs in by.items())
    stated = (
        f"requires={{{entries}}}, keyed by the ibis.param shown as {' and '.join(by)} "
        f"({ON_PARAMETER})"
    )
    return f"{stated}; on the clock, {ON_CLOCK}" if clock else stated


def keyed(requires: Any) -> tuple[Any, dict[Any, Sequence[Any]]]:
    """`requires` without its parameters' entries, and those entries by the
    parameter's node: a parameter is an input, keyed as a table is (ruling
    434, C1). The list form is one table's conditions (C4)."""
    if not isinstance(requires, Mapping):
        return requires, {}
    tables: dict[Any, Any] = {}
    params: dict[Any, Sequence[Any]] = {}
    for k, cs in requires.items():
        if isinstance(k, ir.Expr) and isinstance(k.op(), ops.ScalarParameter):
            params[k.op()] = list(cs) if isinstance(cs, list | tuple) else [cs]
        else:
            tables[k] = cs
    return tables, params


class Stated:
    """A condition `requires` states on parameters (ruling 434, C1), as a
    condition on the context: called with the context's table, it reads each
    parameter from its column. Its label is its SQL on those columns
    (`param1 > 0`)."""

    def __init__(self, expr: ir.BooleanValue, columns: Mapping[Any, str]):
        self._expr = expr
        self._columns = dict(columns)
        ctx = ibis.table({c: p.dtype for p, c in self._columns.items()}, name=CONTEXT)
        # The label tells two conditions apart: a rounded number would not.
        tree = exact_text(ctx.select(c=self(ctx))).expressions[0].this
        tree = tree.transform(
            lambda n: sg.exp.column(n.name) if isinstance(n, sg.exp.Column) else n
        )
        self.__name__ = tree.sql(SQL_DIALECT)

    def __call__(self, table: ir.Table) -> ir.BooleanValue:
        mapping = {p: table[c].op() for p, c in self._columns.items()}
        return self._expr.op().replace(mapping).to_expr()  # pyrefly: ignore[bad-return]


#: The clock's range: a run before 1900 or from 3000 on is refused (ruling
#: 448, C1 and C6). Inside it, a date or timestamp a query computes from the
#: clock keeps 1,899 years below and 7,000 above before it leaves the
#: reference's dates (D32), so ordinary clock arithmetic needs no condition.
CLOCK_RANGE = (dt.date(1900, 1, 1), dt.date(3000, 1, 1))


class ClockRange(Stated):
    """The clock's range on one of its columns, as a condition on the context
    that `verify` supplies where a plan reads the clock (ruling 448, C1 and
    C2): the proof assumes it, the report lists it under `sverify_context`
    with the parameters' conditions, and each run checks it on the binding.
    No contract states it (K7)."""

    def __init__(self, column: str, dtype: Any):
        self._column = column
        kind = "DATE" if ibis.dtype(dtype).is_date() else "TIMESTAMP"
        lo, hi = (f"{kind} '{d}'" for d in CLOCK_RANGE)
        self.__name__ = f"{column} >= {lo} AND {column} < {hi}"

    def __call__(self, table: ir.Table) -> ir.BooleanValue:
        c = table[self._column]
        if c.type().is_date():
            lo, hi = (ibis.literal(d) for d in CLOCK_RANGE)
        else:  # midnight of each day, in the column's timestamp type
            lo, hi = (
                ibis.literal(dt.datetime.combine(d, dt.time())).cast(c.type()) for d in CLOCK_RANGE
            )
        return (c >= lo) & (c < hi)


def clock_ranges(context: ibis.Schema | None) -> list[ClockRange]:
    """The clock's range on each clock column `context` holds (ruling 448). An opaque
    `now` (ruling 632) has none: nothing computes with it."""
    return [
        ClockRange(c, context[c])
        for c in CLOCK
        if context is not None and c in context and not context[c].is_binary()
    ]


def stated(
    by_param: Mapping[Any, Sequence[Any]],
    unbound: Mapping[Any, str],
    literals: Mapping[Any, Any],
) -> list[Stated]:
    """The conditions `requires` states under parameters (`keyed`), on the
    context's columns: `_` is the key's parameter, and a condition may read
    the other parameters too (`lo <= hi`). A parameter `verify` binds is
    read as its value (`literals`).

    Raises:
        ValueError: A key is a parameter `verify` binds (ruling 434, C7), or
            one the plan does not read; or a condition is not an Ibis
            boolean expression over the plan's parameters: a SQL string,
            `unique`, `references` or `max_rows`, or one that reads a table.
    """
    out: list[Stated] = []
    for p, conds in by_param.items():
        if p in literals:
            raise ValueError(
                f"requires: ibis.param({p.dtype}) is bound at verify (params=), so no condition "
                "on it is assumed; check its value before verify, or leave it unbound and keep "
                "its condition in requires"
            )
        if p not in unbound:
            raise ValueError(
                f"requires: a key is an ibis.param({p.dtype}) the plan does not read; the keys "
                "are the plan's tables and the unbound parameters it reads"
            )
        key = shown(unbound[p], p.dtype, bound=False)
        for c in conds:
            expr = _on_parameter(c, p, key)
            reads = expr.op().find(ops.ScalarParameter)
            if other := [q for q in reads if q not in unbound and q not in literals]:
                ty = other[0].dtype  # pyrefly: ignore[missing-attribute]
                raise ValueError(
                    f"requires: a condition under {key} reads an ibis.param({ty}) the plan does "
                    "not read"
                )
            expr = expr.op().replace(dict(literals)).to_expr()
            out.append(Stated(expr, {q: unbound[q] for q in reads if q in unbound}))
    return out


def _on_parameter(c: Any, p: Any, key: str) -> ir.BooleanValue:
    """The condition `c` under the parameter `p`: an Ibis boolean expression
    over parameters only, or a deferred where `_` is `p` (ruling 434, C1).

    Raises:
        ValueError: `c` is of another kind, or reads a table.
    """
    if isinstance(c, str):
        raise ValueError(
            f"requires: {c!r} under {key} is a SQL string; a parameter's condition is an Ibis "
            "boolean expression, such as _ > 0"
        )
    if isinstance(c, Deferred):
        c = c.resolve(p.to_expr())
    if not isinstance(c, ir.BooleanValue):
        what = getattr(c, "_label", None) or type(c).__name__
        raise ValueError(
            f"requires: {what} under {key} is not supported: a parameter's condition is an "
            "Ibis boolean expression, such as _ > 0; unique, references and max_rows hold of "
            "a table's rows"
        )
    if c.op().find(ops.Relation):
        raise ValueError(
            f"requires: a condition under {key} reads a table; a parameter's condition reads "
            "parameters only"
        )
    return c


def refuse_reads(unbound: Mapping[Any, str], requires: Any, ensures: Sequence[Any]) -> None:
    """Refuse a condition under a table, or a postcondition, that reads an
    unbound parameter: it relates two inputs (ruling 434, C3).

    Raises:
        ValueError: Such a condition.
    """
    if not unbound:
        return
    tables = requires.items() if isinstance(requires, Mapping) else [(None, requires or [])]
    for place, conds in [*tables, ("ensures", ensures)]:
        found = [p for p in _parameters_in(conds) if p in unbound]
        if not found:
            continue
        what = (
            "a postcondition"
            if place == "ensures"
            else "a condition in requires"
            if place is None
            else f"a condition in the requires of {place!r}"
        )
        raise ValueError(
            f"{what} reads the unbound parameter "
            f"{shown(unbound[found[0]], found[0].dtype, bound=False)}: a condition across two "
            "inputs is not supported yet; state the parameter's own conditions under its key, "
            "requires={param: [...]}, or write its value in this condition: params= binds the "
            "query only"
        )


def _parameters_in(c: Any) -> list[Any]:
    """The `ibis.param`s a condition reads, through deferreds and the
    wrappers that hold one (`approx`, `threshold`). A function's are not
    read."""
    if isinstance(c, ir.Expr):
        return list(c.op().find(ops.ScalarParameter))
    if isinstance(c, ops.Node):
        return list(c.find(ops.ScalarParameter))
    if isinstance(c, Deferred):
        return _parameters_in(c._resolver)
    if isinstance(c, list | tuple):
        return [p for x in c for p in _parameters_in(x)]
    if isinstance(c, str | int | float | bool) or c is None:
        return []
    out: list[Any] = []
    for slot in getattr(type(c), "__slots__", ()):
        out += _parameters_in(getattr(c, slot, None))
    if (inner := getattr(c, "cond", None)) is not None:
        out += _parameters_in(inner)
    return out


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
        return lift_sql(dialect, _READS_BOTH, {}, semantics).context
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
    (`_checker.EngineEntry.context_fact`): the producer then refuses them, as before.
    Where a fact of the engine refuses them (`context_refused`, Polars) it refuses them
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
            semantics of an engine whose fact refuses them (`context_refused`)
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
    SQL lift reads it (`sql_lift.surface._from_context`). Over the one row it
    is the row's value, NULL included."""
    return ctx.aggregate([ctx[column].max().name(column)])[column].as_scalar().op()


def _clock(expr: ir.Table, found: Sequence[Any], semantics: str) -> dict[str, Any]:
    """The clock's columns where `expr` reads `ibis.now()` or `ibis.today()`
    (`found`) under `semantics`, else none: the engine's fact gates them
    (ruling 386, K4).

    Raises:
        ProducerUnsupported: An engine fact refuses it (`EngineEntry.context_refused`).
        EngineMissingError: As `_checker.engine_entry`.
    """
    backend = _backend(expr)
    # The portable semantics (no plugin) reads it too; an engine only with its fact.
    named = [semantics] if backend is None else [semantics, _engines.BACKENDS.get(backend)]
    plugins = [_plugins.need(e) for e in named if e is not None]
    entries = [_checker.engine_entry(p) for p in plugins if p is not None]
    if fact := next((e.context_refused for e in entries if e.context_refused), None):
        _refuse_per_call(found[0], fact)
    if None in named or not all(e.context_fact for e in entries):
        return {}
    return {"now": ops.TimestampNow().dtype, "today": ops.DateNow().dtype}


def _refuse_per_call(op: Any, fact: str) -> None:
    """Refuse `ibis.now()` or `ibis.today()` where the engine's Ibis backend
    gives each call a value of its own (`EngineEntry.context_refused`), with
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
    is the UTC wall clock. Any binding in the clock's range is sound, since
    every theorem holds for each, and each run checks the range (ruling
    448); this one is reproducible from the report, which shows it."""
    at = (at or dt.datetime.now(dt.UTC)).astimezone(dt.UTC)
    values: dict[str, Any] = {"now": at, "today": at.date(), **(params or {})}
    columns = []
    for f in schema:
        if f.name in CLOCK and pa.types.is_binary(f.type):  # opaque: ruling 632
            raise Unsupported(
                "the query gives CURRENT_TIMESTAMP as an output, of a type sverify doesn't read, "
                "so a run has no value for it",
                hint="run the SQL on its own engine, or pass the time in as a column or a constant",
                construct="function current_timestamp",
            )
        v = values[f.name]
        if f.name == "now" and pa.types.is_timestamp(f.type) and f.type.tz is None:
            v = at.replace(tzinfo=None)
        columns.append(pa.array([v], type=f.type))
    return pa.Table.from_arrays(columns, schema=schema)
