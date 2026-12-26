"""What Delta and Iceberg have in common: file statistics as facts,
contracts as SQL, and the record a sink stores with each commit.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.
"""

from __future__ import annotations

import copy
import functools
import json
import math
import re
import urllib.parse
from abc import ABC, abstractmethod
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar, Literal, Self

import ibis
import pyarrow as pa
import sqlglot as sg

from sverify import _plugins
from sverify._cursor import UNRECORDED, cursor_json, cursor_value  # noqa: F401  (re-exported)
from sverify._pipe import Pipeable
from sverify._plugins import SQL_DIALECT
from sverify._state import arrow_of
from sverify._store import sql_store
from sverify._unsupported import MemoryLimitError, SverifyError
from sverify._weighted import through
from sverify.conditions import TableCondition, Unique, resolve
from sverify.contracts import Fact, _prove_from
from sverify.ibis_substrait.numbers import exact_text
from sverify.incremental import IncrementalView, Snapshot, SourceBatch, same_plan
from sverify.plan_json import is_utc
from sverify.report import Condition


@dataclass(frozen=True)
class ColumnStats:
    """One file's statistics for one column; None is unknown (`ColStats` in
    `analysis/Sverify/Analysis/TableFormat.lean`)."""

    lo: Any
    hi: Any
    nulls: int | None
    rows: int | None = None
    """The file's row count, to tell a file of NULLs."""
    nans: int | None = None
    """NaN count of a double column (Iceberg); writers leave NaN out of the
    minimum and maximum."""


def _bounded(t: pa.DataType) -> bool:
    """Types whose minimum and maximum statistics become bounds: integers,
    doubles, dates and microsecond timestamps, instants (UTC) included (D53).

    Not strings (writers truncate their bounds, and the checker has no string
    order: #17), decimals (not modelled: #27), timestamps in another zone, nor
    other units and floats."""
    return (
        pa.types.is_integer(t)
        or pa.types.is_float64(t)
        or pa.types.is_date32(t)
        or (pa.types.is_timestamp(t) and t.unit == "us" and (t.tz is None or is_utc(t.tz)))
    )


_CONTAINER_SCHEMES = frozenset({"abfs", "abfss", "az", "wasb", "wasbs"})
"""Schemes whose user part names the container
(`abfss://container@account.dfs.core.windows.net/path`): `public_uri` keeps
it and drops a password."""


def public_uri(uri: str) -> str:
    """`uri` as sverify records it: the scheme, host, port and path, without
    userinfo (`user:password@`), query string or fragment. A path, an
    Iceberg identifier or any other text without `://` comes back as it is.

    Every URI that goes into a record, a report, an export or an event goes
    through this: the sink's `location`, `started`, `credentials[].location`,
    the ODCS `physicalName` and the OpenLineage namespace."""
    if "://" not in uri:
        return uri
    scheme, user, rest = _userinfo(uri)
    parts = urllib.parse.urlsplit(f"{scheme}://{rest}")
    host = parts.netloc
    if user is not None and parts.scheme.lower() in _CONTAINER_SCHEMES:
        host = f"{user.partition(':')[0]}@{host}"
    return f"{parts.scheme}://{host}{parts.path}"


_STORE_SCHEMES = frozenset({"s3", "s3a", "gs", "gcs", "file"}) | _CONTAINER_SCHEMES
"""Schemes of object stores and files. Their authority is a bucket or a
container, which holds no `:`, and an `@` in their path is part of a table's
name, so `public_uri` keeps it."""


def _userinfo(uri: str) -> tuple[str, str | None, str]:
    """`(scheme, userinfo, rest)` of a URI with `://`, the userinfo None
    where it has none.

    A URL parser ends the authority at the first `/`, `?` or `#`, so a
    password that holds one unescaped would stay in the host or the path
    (#3704). Outside the object stores the userinfo is therefore what stands
    before the last `@`, which may drop part of a path that holds an `@`. An
    object store's path is a table's identity and is kept: there the userinfo
    is the authority's, as a URL parser reads it, and runs to the last `@`
    only where the authority holds a `:` and no `@`, which no bucket does. A
    `file://` URI has none."""
    scheme, _, rest = uri.partition("://")
    if scheme.lower() in _STORE_SCHEMES:
        authority = re.split(r"[/?#]", rest, maxsplit=1)[0]
        if "@" in authority:
            user, _, host = authority.rpartition("@")
            return scheme, user, host + rest[len(authority) :]
        cut_short = ":" in authority and "@" in rest and scheme.lower() != "file"
        if not cut_short:
            return scheme, None, rest
    user, at, rest = rest.rpartition("@")
    return scheme, user if at else None, rest


def has_userinfo(uri: str) -> bool:
    """Whether `uri` carries credentials in its userinfo: `user:password@`,
    or a bare `user@` outside the container schemes `public_uri` keeps."""
    if "://" not in uri:
        return False
    scheme, user, _ = _userinfo(uri)
    return user is not None and (":" in user or scheme.lower() not in _CONTAINER_SCHEMES)


def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _literal(t: pa.DataType, v: Any) -> str | None:
    """`v` as a SQL literal of type `t`, or None for a double that is not
    finite (no bound)."""
    if pa.types.is_integer(t):
        return str(int(v))
    if pa.types.is_floating(t):
        return repr(float(v)) if math.isfinite(v) else None
    if pa.types.is_date32(t):
        return f"DATE '{v.isoformat()}'"
    if getattr(v, "tzinfo", None) is not None:
        # An instant: its literal carries the offset, so no session zone is read.
        text = v.astimezone(UTC).isoformat(sep=" ", timespec="microseconds")
        return f"TIMESTAMPTZ '{text}'"
    return f"TIMESTAMP '{v.isoformat(sep=' ', timespec='microseconds')}'"


def stats_facts(
    files: Sequence[Mapping[str, ColumnStats]],
    schema: pa.Schema,
    source: str,
    *,
    hi_slack: timedelta = timedelta(0),
) -> list[Fact]:
    """Facts about every row of a table made of `files`, from the join of
    the files' statistics (`stats_table` in `analysis/Sverify/Analysis/TableFormat.lean`):
    a column without NULLs is NOT NULL; a bounded column lies between the
    least minimum and the greatest maximum, or is NULL if some file has NULLs
    (`stats_fact`); a column of files of NULLs is NULL (`stats_all_null`).
    A file missing a NULL count makes the column unknown, one missing a
    minimum or maximum drops that side. A double's maximum is used only if
    every file counts no NaN (NaN is above every bound). `hi_slack` widens
    timestamp maxima that the format truncates."""
    if not files:
        return []
    out = []
    for f in schema:
        stats = [file.get(f.name) for file in files]
        if any(s is None or s.nulls is None for s in stats):
            continue
        known = [s for s in stats if s is not None]
        nulls = sum(s.nulls or 0 for s in known)
        col = q(f.name)
        # A file of NULLs bounds nothing (`ColStats.aval`).
        valued = [s for s in known if s.rows is None or s.nulls != s.rows]
        if not valued:
            out.append(Fact(f"{col} IS NULL", source))
            continue
        sides = []
        if _bounded(f.type):
            sides = _sides(f.type, valued, hi_slack)
        bounds = [f"{col} {op} {v}" for op, v in sides]
        if nulls == 0:
            out.append(Fact(" AND ".join([f"{col} IS NOT NULL", *bounds]), source))
        elif bounds:
            out.append(Fact(f"{col} IS NULL OR ({' AND '.join(bounds)})", source))
    return out


def not_null_columns(condition: str) -> set[str]:
    """The columns `condition` reads as NOT NULL when it must hold on every
    row: those where a NULL makes one of its top-level conjuncts NULL, and
    those it states `IS NOT NULL`. Delta's writers refuse a row whose CHECK
    is NULL (#3121, T4). Empty where it cannot be read."""
    try:
        tree = sg.parse_one(condition, read="postgres")
    except sg.errors.ParseError:
        return set()

    def strict(n: sg.exp.Expr) -> set[str]:
        # The columns whose NULL makes `n` NULL.
        if isinstance(n, sg.exp.Column):
            return {n.name}
        if isinstance(n, sg.exp.Paren | sg.exp.Neg | sg.exp.Cast | sg.exp.Not):
            return strict(n.this)
        if isinstance(n, sg.exp.In | sg.exp.Between):
            return strict(n.this)
        if isinstance(
            n,
            sg.exp.EQ
            | sg.exp.NEQ
            | sg.exp.GT
            | sg.exp.GTE
            | sg.exp.LT
            | sg.exp.LTE
            | sg.exp.Add
            | sg.exp.Sub
            | sg.exp.Mul
            | sg.exp.Div
            | sg.exp.Like,
        ):
            return strict(n.this) | strict(n.expression)
        return set()

    out: set[str] = set()
    for part in tree.flatten() if isinstance(tree, sg.exp.And) else [tree]:
        part = part.unnest()
        # `x IS NOT NULL`, as SQLGlot reads it (a negated `Is`, or `NOT x IS NULL`).
        wrapped = isinstance(part, sg.exp.Not)
        test = part.this if wrapped else part
        if (
            isinstance(test, sg.exp.Is)
            and isinstance(test.expression, sg.exp.Null)
            and isinstance(test.this, sg.exp.Column)
        ):
            if wrapped != bool(test.args.get("negate")):
                out.add(test.this.name)
        else:
            out |= strict(part)
    return out


def contradiction(
    table_facts: Sequence[Fact],
    files: Sequence[Mapping[str, ColumnStats]],
    schema: pa.Schema,
    source: str,
) -> str | None:
    """Why the table's metadata contradicts itself, if it does: a column the
    schema or a constraint makes NOT NULL whose files count a NULL. A count
    above zero says a NULL exists, whatever the other files say (ruling 380)."""
    nulls: dict[str, int] = {}
    for file in files:
        for col, stats in file.items():
            if stats.nulls:
                nulls[col] = nulls.get(col, 0) + stats.nulls
    if not nulls:
        return None
    said = {f.name: "schema" for f in schema if not f.nullable}
    for fact in table_facts:
        for col in not_null_columns(fact.condition):
            said.setdefault(col, fact.source)
    for col, why in said.items():
        if nulls.get(col):
            return (
                f"metadata contradicts itself: {col} NOT NULL ({why}) with {nulls[col]} "
                f"NULL(s) counted ({source})"
            )
    return None


def rows_fact(files: Sequence[Mapping[str, ColumnStats]], source: str) -> list[Fact]:
    """A cap on the rows of a table made of `files`: the sum of their record
    counts, when every file has one. A file's count covers its deleted
    rows too, so it bounds the rows a scan or a filter reads."""
    counts = [next(iter(f.values())).rows if f else None for f in files]
    if any(n is None for n in counts):
        return []
    return [Fact("TRUE", source, rows=sum(n for n in counts if n is not None))]


def _sides(t: pa.DataType, files: Sequence[ColumnStats], hi_slack: timedelta) -> list[tuple]:
    """The bounds of the join of `files`, as (operator, literal) pairs."""
    double = pa.types.is_floating(t)

    def usable(v: Any) -> bool:
        return v is not None and not (double and math.isnan(v))

    out = []
    if all(usable(s.lo) for s in files):
        lo = _literal(t, min(s.lo for s in files))
        if lo is not None:
            out.append((">=", lo))
    if all(usable(s.hi) for s in files) and not (double and any(s.nans != 0 for s in files)):
        hi = max(s.hi for s in files)
        if isinstance(hi, datetime):
            hi += hi_slack
        lit = _literal(t, hi)
        if lit is not None:
            out.append(("<=", lit))
    return out


FILTER = "source filter"


def not_true(where: str) -> str:
    """SQL that is TRUE exactly where `where` is not (FALSE or NULL)."""
    return f"CASE WHEN ({where}) THEN FALSE ELSE TRUE END"


def _is_string(t: pa.DataType) -> bool:
    return pa.types.is_string(t) or pa.types.is_large_string(t)


def _str_literal(e: sg.exp.Expr) -> str | None:
    return e.this if isinstance(e, sg.exp.Literal) and e.is_string else None


def str_may_true(where: sg.exp.Expr, bounds: Mapping[str, tuple[Any, Any]]) -> bool:
    """Whether `where` may be TRUE on a row of a file whose string columns
    lie within `bounds` (column -> (minimum, maximum), either None), where
    either bound may be cut to a prefix (`StrStats.mayTrue` in
    `analysis/Sverify/Analysis/Pruning.lean`, proved by `strPrune_sound`): every value
    is at least the minimum, and every value cut to the maximum's length is
    at most the maximum. `AND` needs both sides, `OR` and `IN` one, and a
    comparison of a string column with a string literal its bounds; anything
    else may be TRUE. Python compares strings by code point, as Lean and the
    Parquet statistics do."""
    e = where.unnest() if isinstance(where, sg.exp.Paren) else where
    if isinstance(e, sg.exp.And):
        return str_may_true(e.left, bounds) and str_may_true(e.right, bounds)
    if isinstance(e, sg.exp.Or):
        return str_may_true(e.left, bounds) or str_may_true(e.right, bounds)
    if isinstance(e, sg.exp.In) and not e.args.get("query"):
        return any(
            str_may_true(sg.exp.EQ(this=e.this, expression=k), bounds) for k in e.expressions
        )
    ops: dict[type, str] = {
        sg.exp.EQ: "=",
        sg.exp.LT: "<",
        sg.exp.LTE: "<=",
        sg.exp.GT: ">",
        sg.exp.GTE: ">=",
    }
    op = ops.get(type(e))
    if op is None or not isinstance(e, sg.exp.Binary):
        return True
    col, k = e.left, _str_literal(e.right)
    if k is None:  # `k < col` is `col > k`
        col, k = e.right, _str_literal(e.left)
        op = {"<": ">", "<=": ">=", ">": "<", ">=": "<="}.get(op, op)
    if k is None or not isinstance(col, sg.exp.Column) or col.name not in bounds:
        return True
    if col.table:
        # `s.x` is a field of struct `s`, not the top-level column `x` whose
        # bounds these are (#4311).
        return True
    lo, hi = bounds[col.name]

    def may_ge() -> bool:  # some x >= k (`StrStats.mayGe`)
        return hi is None or k[: len(hi)] <= hi

    def may_le() -> bool:  # some x <= k (`StrStats.mayLe`)
        return lo is None or lo <= k

    if op == "=":
        return may_le() and may_ge()
    if op == "<":
        return lo is None or lo < k  # `StrStats.mayLt`
    if op == "<=":
        return may_le()
    return may_ge()  # `>` and `>=`


def _str_bounds(stats: Mapping[str, ColumnStats], schema: pa.Schema) -> dict[str, tuple]:
    """The string bounds of a file's statistics, by column."""
    out = {}
    for f in schema:
        s = stats.get(f.name)
        if s is None or not _is_string(f.type):
            continue
        lo = s.lo if isinstance(s.lo, str) else None
        hi = s.hi if isinstance(s.hi, str) else None
        if lo is not None or hi is not None:
            out[f.name] = (lo, hi)
    return out


def prune(
    files: Mapping[str, Mapping[str, ColumnStats]],
    schema: pa.Schema,
    where: str,
    *,
    hi_slack: timedelta = timedelta(0),
) -> set[str]:
    """The files that may hold rows passing `where`. A file is skipped only
    if its string bounds rule `where` out (`str_may_true`, `strStats_prune`
    in `analysis/Sverify/Analysis/Pruning.lean`), or if Lean proves from the facts its
    statistics give that `where` is not TRUE on any of its rows
    (`contract_sound`, `stats_prune`). Then filtering the table reads the
    same rows as filtering the other files (`prune_sound` in
    `analysis/Sverify/Analysis/TableFormat.lean`), and every plan linear in the source
    gives the same result (`Rel.eval_pruned`)."""
    table = ibis.table(ibis.Schema.from_pyarrow(schema), name="file")
    try:
        tree: sg.exp.Expr | None = sg.parse_one(where, read=SQL_DIALECT)
    except sg.errors.ParseError:
        tree = None
    keep = set()
    for path, stats in files.items():
        if tree is not None and not str_may_true(tree, _str_bounds(stats, schema)):
            continue
        facts = [f.condition for f in stats_facts([stats], schema, "file", hi_slack=hi_slack)]
        if not facts or not all(_prove_from(table, facts, [not_true(where)])):
            keep.add(path)
    return keep


# A source's `where` is read by DuckDB (`filter_rows`) and by sverify's own
# model (`prune`). It may call a function only where DuckDB's catalogue says
# its value is a function of its arguments: a name in no catalogue (a
# function or macro of the user's own), a VOLATILE one, a window or an
# aggregate is refused, as is a subquery (#5740, ruling 565). DuckDB also
# counts as stable within a query the functions that read the clock or the
# connection, which are named here, and the calendar functions of a zoned
# timestamp (`_ZONE`), which read the `TimeZone` setting: `filter_rows` pins
# none, so they read the host's zone until #5677 pins it, and are accepted as
# they are read today. A test holds both lists against DuckDB's catalogue.
_CLOCK = frozenset(
    [
        "current_database",
        "current_date",
        "current_localtime",
        "current_localtimestamp",
        "current_schema",
        "current_schemas",
        "current_setting",
        "get_current_time",
        "get_current_timestamp",
        "getvariable",
        "in_search_path",
        "now",
        "today",
        "transaction_timestamp",
        "txid_current",
    ]
)
_ZONE = frozenset(
    [
        "+",
        "-",
        "age",
        "century",
        "date_diff",
        "date_part",
        "date_sub",
        "date_trunc",
        "datediff",
        "datepart",
        "datesub",
        "datetrunc",
        "day",
        "dayname",
        "dayofmonth",
        "dayofweek",
        "dayofyear",
        "decade",
        "era",
        "generate_series",
        "hour",
        "isodow",
        "isoyear",
        "julian",
        "last_day",
        "make_timestamptz",
        "microsecond",
        "millennium",
        "millisecond",
        "minute",
        "month",
        "monthname",
        "quarter",
        "range",
        "second",
        "strftime",
        "time_bucket",
        "timezone",
        "timezone_hour",
        "timezone_minute",
        "week",
        "weekday",
        "weekofyear",
        "year",
        "yearweek",
    ]
)
_CLOCK_WORDS = frozenset(
    ["current_date", "current_time", "current_timestamp", "localtime", "localtimestamp"]
)
"""The spellings DuckDB reads as a keyword, which its parser gives as a column."""


@functools.cache
def _catalogue() -> dict[str, tuple[set[str], set[str]]]:
    """DuckDB's functions by name: the stabilities and the kinds of their overloads."""
    rows = duckdb.connect().sql(
        "SELECT function_name, stability, function_type FROM duckdb_functions()"
    )
    out: dict[str, tuple[set[str], set[str]]] = {}
    for name, stability, kind in rows.fetchall():
        stabilities, kinds = out.setdefault(name.lower(), (set(), set()))
        stabilities.add(stability)
        kinds.add(kind)
    return out


def _walk(x: Any, found: list[tuple[str, str]]) -> None:
    if isinstance(x, dict):
        match x.get("class"):
            case "FUNCTION":
                found.append(("function", str(x["function_name"]).lower()))
            case "WINDOW":
                found.append(("window", "a window function"))
            case "SUBQUERY":
                found.append(("query", "a query"))
            case "COLUMN_REF":
                name = str(x["column_names"][-1]).lower()
                if name in _CLOCK_WORDS:
                    found.append(("function", name))
        for v in x.values():
            _walk(v, found)
    elif isinstance(x, list):
        for v in x:
            _walk(v, found)


def refuse_row_dependent(where: str, source: str) -> None:
    """Raise `ValueError` unless `where` is a fact about the row alone. A
    source tests each change by itself, once, when it arrives: a condition
    that reads the clock, a random value, a window, an aggregate or another
    query gives another answer later, and a row filtered then is never
    tested again, though the node is proved. Fails closed: a function DuckDB
    does not list is refused too."""
    why = f"the where of source {source!r} "
    advice = (
        "a source tests each row once, as it arrives. Put the condition in the node's query, "
        "which is computed on every refresh; a table built under this where lacks the rows it "
        "held back, and is rebuilt when the condition moves there"
    )
    con = duckdb.connect()
    try:
        raw = con.sql("SELECT json_serialize_sql(?)", params=[f"SELECT * FROM t WHERE {where}"])
        tree = json.loads(raw.fetchall()[0][0])
    except Exception as e:  # noqa: BLE001 - DuckDB's parser error, whatever its class
        raise ValueError(f"{why}cannot be read: {e}") from None
    if tree.get("error"):
        raise ValueError(f"{why}cannot be read: {tree['error_message']}")
    found: list[tuple[str, str]] = []
    _walk(tree["statements"][0]["node"]["where_clause"], found)
    catalogue = _catalogue()
    for kind, name in found:
        if kind != "function":
            raise ValueError(f"{why}reads {name}, which is not a fact about the row: {advice}")
        stabilities, kinds = catalogue.get(name, (set(), set()))
        if name in _CLOCK or name in _CLOCK_WORDS:
            raise ValueError(f"{why}reads {name}, the clock or the connection: {advice}")
        if not stabilities:
            raise ValueError(
                f"{why}calls {name}, which DuckDB does not list as a function: {advice}"
            )
        if "VOLATILE" in stabilities:
            raise ValueError(f"{why}calls {name}, which is not a function of the row: {advice}")
        if kinds & {"aggregate", "window"} and not kinds & {"scalar", "macro"}:
            raise ValueError(f"{why}calls {name}, which reads other rows: {advice}")


def filter_rows(table: pa.Table, where: str) -> pa.Table:
    """The rows of `table` on which `where` is TRUE (`Store.filter_rows`, of the
    engine whose SQL it is).

    Raises:
        EngineMissingError: That engine is not installed.
    """
    rows = sql_store().filter_rows(table, where)
    if rows is None:
        raise SverifyError(
            f"no installed engine runs the SQL condition {where!r}; install 'sverify[duckdb]'"
        )
    return rows


def condition_sql(cond: Condition, schema: ibis.Schema) -> str | None:
    """A row condition as a standalone SQL expression over the columns, or
    None if it has none (`unique`, `references`)."""
    if isinstance(cond, TableCondition):
        return None
    if isinstance(cond, str):
        return cond
    t = ibis.table(schema, name="t")
    select = exact_text(t.select(c=resolve(cond, t)))
    expr = select.expressions[0].this  # type: ignore[attr-defined]
    for col in expr.find_all(sg.exp.Column):
        col.set("table", None)
    for ident in expr.find_all(sg.exp.Identifier):
        if re.fullmatch(r"[a-z_][a-z0-9_]*", ident.name):
            ident.set("quoted", False)
    return expr.sql(dialect="postgres")


def not_null_column(sql: str) -> str | None:
    """The column of a condition that says exactly `col IS NOT NULL`."""
    e = sg.parse_one(sql, read="postgres")
    if isinstance(e, sg.exp.Paren):
        e = e.this
    if isinstance(e, sg.exp.Not):
        e, negated = e.this, True
    else:
        negated = bool(e.args.get("negate"))
    if (
        negated
        and isinstance(e, sg.exp.Is)
        and isinstance(e.this, sg.exp.Column)
        and isinstance(e.expression, sg.exp.Null)
    ):
        return e.this.name
    return None


#: The version of the sink's contract record's format (`Contract.format`).
#: Format 3 (1.0) names the semantics `semantics`, which format 2 called
#: `profile`; format 2 named the node `node`, which format 1 called `view`.
CONTRACT_FORMAT = 3


@dataclass(kw_only=True)
class Contract:
    """What a sink records with each commit: which plan produced the data,
    from which source versions, and what it proved about every row.

    `DeltaSource.contract()` and `IcebergSource.contract()` read it back.
    sverify builds it, and a sink of your own stores `to_json()` and reads it
    back with `from_json`: user code does not construct one. Its fields are
    keyword-only.

    Attributes:
        node: The stored node's name.
        sources: The version of every source table the state was computed
            from.
        not_null: Columns the node proves NOT NULL: stated in `ensures`
            (`_.col.notnull()`), or shown never NULL by its proved report
            (not nullable in `Report.output`).
        unique: Column sets the node proves unique.
        cursors: The cursor of every source that can restore its table from
            one (`Source.restore`), at its version in `sources`.
        table_ids: The id of every source table that has one (a Delta
            table's `metaData.id`), at its version in `sources`.
        fingerprints: What identifies every source that names its place
            where it has no table id (a Flight server and table), by name.
    """

    node: str
    plan: str
    """sha256 of the plan as Lean wrote it."""
    sources: dict[str, int]
    epoch: int
    """Sum of the source versions: grows with every refresh that changes
    anything, so it identifies the commit for exactly-once writes."""
    not_null: list[str]
    checks: dict[str, str]
    """Constraint name -> SQL."""
    unique: list[list[str]]
    digests: dict[str, str] = field(default_factory=dict)
    """Content digest of each static table (`StaticSource`) the node read,
    of each source that cannot restore (`Source` without `restore`), and of
    each stored node whose sink cannot be read back, at its version in
    `sources`: their versions do not tell contents apart across processes
    (#889, #965, #6086)."""
    cursors: dict[str, Any] = field(default_factory=dict)
    """The cursor of each source the node read whose cursors last across
    processes (`sverify.io.Source.restore`), at its version in `sources`, as
    `cursor_json` encodes it."""
    table_ids: dict[str, str] = field(default_factory=dict)
    """The id of each source table that has one (`DeltaSource`: the table's
    `metaData.id`), at its version in `sources`. A table dropped and created
    again at the same location has a new id, and versions that start over:
    a state recorded from the old table is not one of the new table's."""
    fingerprints: dict[str, str] = field(default_factory=dict)
    """What identifies each source that names its place and has no table id
    (`Source._fingerprint`: a Flight server and table). Two writers of one
    sink that read different sources under one name show it here; a record
    without it (written before it) names none."""
    conditions: dict[str, dict[str, str]] | None = None
    """The conditions that set rows aside (`on_violation="quarantine"`) on
    each source table the state was computed from, by their text
    (`sverify.conditions.condition_text`), with their policy, for the tables
    with any: the state holds none of the rows they set aside. None where the
    record does not say (written before it): a restarted job then computes
    the node again, and a reader proves nothing from the record (#3688)."""
    engine: str | None = None
    """The engine that computed the state (`sverify.engines`), None where the
    record does not say: one written before these fields."""
    engine_version: str | None = None
    """The version of the engine's library."""
    sverify: str | None = None
    """The version of sverify that wrote the record. Its facts and checker are
    those of the release."""
    semantics: str | None = None
    """The semantics the plan was verified under (`verify(semantics=...)`);
    the plan's digest includes it unless it is `"portable"`."""
    package: str | None = None
    """For an engine that comes from another package than sverify, that package
    as `name==version`: its facts ship with it."""
    retention: dict[str, Any] | None = None
    """For a node that drops its final time buckets (`arrives_within`), its
    bucket `column`; `final_through`, the start of the last bucket final at
    this commit (ISO 8601; None while the sink holds none, and for a node that
    filters its groups while the watermark has passed none); and `expired`, how many rows
    of final buckets the sources expired over the sink's history (None where
    that is not known). The sink may be the only copy of those buckets, so a
    restart that cannot resume from this record refuses to compute the node
    again over them, and one that recomputes from the recorded versions
    refuses where `expired` is not 0 (ruling 464). None for any other node,
    and in records written before this field."""

    writes: int | None = None
    """The sink's writes since its last compaction, this one included, where
    it compacts (`compact_every`): the next process counts on from it. None
    where the sink does not compact or the record does not say."""
    format: int = CONTRACT_FORMAT
    """The version of the record's format (`CONTRACT_FORMAT`,
    `sverify/schemas/sink-contract.schema.json`). It changes only with a
    record a reader of the previous format cannot read, which 1.x never
    writes (`docs/stability.md`). A record without it was written before
    0.5 and reads as format 1; format 1 named the node `view`, and formats
    1 and 2 named the semantics `profile`."""

    def _unrecorded(
        self,
        guarantees: Sequence[Condition],
        proved_not_null: Sequence[str],
        schema: ibis.Schema,
    ) -> list[Condition]:
        """The guarantees of a node whose promise (`_promised`) this record
        lacks: a NOT NULL column it doesn't list, a CHECK whose text it
        doesn't have, a unique set no key of it implies (a smaller key
        implies a larger one). A method, so the view checking a resume
        (`IncrementalView._check_resumed`) needs no import from `io`."""
        texts, seen = set(self.checks.values()), set(self.not_null)
        out: list[Condition] = []
        for kind, value, c in _promised(guarantees, proved_not_null, schema):
            if kind == "unique":
                carried = any(set(u) <= set(value) for u in self.unique)
            elif kind == "check":
                carried = value in texts
            else:
                carried = value in seen
                seen.add(value)
            if not carried:
                out.append(c)
        return out

    def to_json(self) -> str:
        """The contract as JSON, as sinks store it.

        Returns:
            A JSON object with the contract's fields, keys sorted, in the
            format of `sverify/schemas/sink-contract.schema.json`.
        """
        return json.dumps({k: v for k, v in self.__dict__.items() if v is not None}, sort_keys=True)

    @staticmethod
    def from_json(text: str) -> Contract:
        """A contract from what `to_json` wrote, by this version of sverify
        or an earlier one. Keys this version does not know, which a later
        1.x version may add, are left out.

        Args:
            text: The JSON `to_json` wrote.

        Returns:
            The contract.

        Raises:
            ValueError: The record's `format` is not a whole number of 1 or
                more (#4354, T35), or is newer than this version reads. A
                record of an earlier format reads as this one.
        """
        data = json.loads(text)
        fmt = data.get("format", 1)
        if isinstance(fmt, bool) or not isinstance(fmt, int) or fmt < 1:
            raise ValueError(
                f"the sink's contract record has format {fmt!r}, not a whole number of 1 or more"
            )
        if fmt > CONTRACT_FORMAT:
            raise ValueError(
                f"the sink's contract record has format {fmt!r}, and this version of "
                f"sverify reads format {CONTRACT_FORMAT} or older: upgrade sverify"
            )
        if fmt < 2 and "view" in data:
            data = {**data, "node": data["view"]}
        if fmt < 3 and "profile" in data:
            data = {**data, "semantics": data["profile"]}
        known = Contract.__dataclass_fields__
        return Contract(**{k: v for k, v in data.items() if k in known and k != "format"})


class ConcurrentWriteError(SverifyError, RuntimeError):
    """Another writer committed to a sink between the moment this refresh
    read what the sink holds (`Sink.contract()`) and its own commit: two
    processes refreshing the same sink. This refresh's write was not
    committed, and the sink keeps the other writer's state. A refresh tries
    twice, reading the sink and the sources again, before it raises this, but
    once where the other state is another plan's. The next refresh writes this
    process's state, or skips if the sink already holds it."""

    code = "concurrent_write"
    _another_plan = False
    """Whether another plan committed: the refresh doesn't try again."""


@dataclass(kw_only=True)
class SinkWrite:
    """What storing a node's state did, in any sink.

    Built by keyword: a sink of your own may return one from `write`.

    `mode` is how: `created` the table, `overwrite` it, `merge` the change
    (Delta), `append` the new rows or write the change `row_level` (Iceberg),
    `update` it with the change (a sink of your own), or `skipped` a state
    the table already holds. `version` is the table's version afterwards;
    `constraints` are the CHECK constraints the table has for the node's
    guarantees (Delta). `print` it for a one-line summary. A refresh's
    report lists the writes it made.

    Attributes:
        mode: `"created"` (the first write made the table), `"overwrite"`
            (the table's rows were replaced), `"merge"` (the change in one
            MERGE commit, Delta), `"append"` (the change only added rows,
            Iceberg), `"row_level"` (position deletes and new rows in one
            snapshot, Iceberg), `"update"` (the change, written by a sink of
            your own) or `"skipped"` (the table already has this state's
            epoch).
        version: The table's version afterwards (Delta), its snapshot
            sequence number (Iceberg), or None if the sink has no versions.
        contract: What the commit recorded.
        inserts: Rows written.
        deletes: Rows deleted.
        constraints: The table's CHECK constraints from the node's
            guarantees, by name (Delta; empty for Iceberg).
        cause: Why the table's rows were replaced rather than changed or
            skipped: another plan's or other conditions' rows, rows of
            another table or of a version the source no longer holds, rows
            another writer changed, or a view that reads the context. None
            for a write that replaced nothing for such a reason.
    """

    mode: Literal["created", "overwrite", "merge", "append", "row_level", "update", "skipped"]
    version: int | None
    contract: Contract
    inserts: int = 0
    deletes: int = 0
    constraints: dict[str, str] = field(default_factory=dict)
    cause: str | None = None

    def __str__(self) -> str:
        src = ", ".join(f"{t}@v{n}" for t, n in self.contract.sources.items())
        if self.mode == "skipped":
            at = "" if self.version is None else f" (v{self.version})"
            return f"{self.contract.node} from {src}: already committed{at}"
        at = "" if self.version is None else f" v{self.version}"
        return (
            f"{self.contract.node} from {src}: {self.mode.replace('_', ' ')}{at}, "
            f"{self.inserts} row(s) written, {self.deletes} deleted"
            + ("" if self.cause is None else f" ({self.cause})")
        )


def _promised(
    guarantees: Sequence[Condition], proved_not_null: Sequence[str], schema: ibis.Schema
) -> list[tuple[str, Any, Condition]]:
    """Each promise a sink's contract record makes about every row, with the
    guarantee it comes from: `("not_null", column)`, `("check", sql)` or
    `("unique", columns)`. The columns the node's proved report shows never
    NULL come last, as `_.column.notnull()`. A guarantee no SQL states
    (`max_rows`) makes none."""
    out: list[tuple[str, Any, Condition]] = []
    for c in guarantees:
        if isinstance(c, Unique):
            out.append(("unique", list(c.cols), c))
            continue
        sql = condition_sql(c, schema)
        if sql is None:
            continue
        col = not_null_column(sql)
        out.append(("not_null", col, c) if col is not None else ("check", sql, c))
    named = {v for kind, v, _ in out if kind == "not_null"}
    out += [
        ("not_null", col, ibis._[col].notnull())
        for col in proved_not_null
        if col in schema and col not in named
    ]
    return out


def _promises(
    guarantees: Sequence[Condition], proved_not_null: Sequence[str], schema: ibis.Schema
) -> tuple[list[str], dict[str, str], list[list[str]]]:
    """What a sink's contract record promises about every row (`_promised`):
    the NOT NULL columns, the CHECK constraints by name, and the unique
    column sets. The one builder of the committed record and the fresh one
    `drift` compares it with."""
    promised = _promised(guarantees, proved_not_null, schema)
    texts = (v for kind, v, _ in promised if kind == "check")
    return (
        [v for kind, v, _ in promised if kind == "not_null"],
        {f"sverify_{i}": sql for i, sql in enumerate(texts, 1)},
        [v for kind, v, _ in promised if kind == "unique"],
    )


@dataclass
class Drift:
    """How a stored node's contract now compares with the one its sink last
    committed (`sverify check --against-sink`, #769): a committed promise
    the fresh node does not prove is `weakened`; a fresh one the record
    lacks is `added`. Each holds `not_null` columns, `checks` as SQL texts
    and `unique` column sets."""

    weakened: dict[str, list[Any]]
    added: dict[str, list[Any]]
    plan_changed: bool
    profiles: tuple[str | None, str]
    """The committed record's profile and the fresh one."""
    why: dict[str, str] = field(default_factory=dict)
    """For a weakened CHECK, why the fresh node does not prove it."""

    def to_dict(self) -> dict[str, Any]:
        return {"weakened": self.weakened, "added": self.added, "plan_changed": self.plan_changed}


def drift(committed: Contract, node: Any) -> Drift:
    """`committed` against what `node`'s sink would record now (ruling 189):
    a NOT NULL column or a unique set by inclusion (a smaller key implies a
    larger one); a CHECK by its SQL text, and one whose text is gone by a
    proof of it as a postcondition of the node. No promise is kept without
    its text in the fresh record or a proof."""
    from sverify.contracts import verify, view_contract

    expr = node._query()._expr
    vc = view_contract(expr)
    not_null, checks, unique = _promises(vc.guarantees, vc.not_null, expr.schema())
    fresh = set(checks.values())
    why: dict[str, str] = {}
    for text in committed.checks.values():
        if text in fresh or text in why:
            continue
        try:
            got = verify(expr, requires=vc.requires, ensures=[text], semantics=vc.semantics)
        except MemoryLimitError:
            raise  # a budget, which the CLI reports as one (exit 5)
        except Exception as e:  # noqa: BLE001 - unreadable now: weakened, with why
            why[text] = f"not proved: sverify cannot read it against the node ({e})"
            continue
        if not got.ensures or not got._holds(got.ensures[0]):
            reason = got.ensures[0].why if got.ensures else "no result"
            why[text] = f"not proved: {reason}"
    weakened = {
        "not_null": [c for c in committed.not_null if c not in not_null],
        "checks": list(why),
        "unique": [u for u in committed.unique if not any(set(k) <= set(u) for k in unique)],
    }
    added = {
        "not_null": [c for c in not_null if c not in committed.not_null],
        "checks": [t for t in checks.values() if t not in committed.checks.values()],
        "unique": [u for u in unique if u not in committed.unique],
    }
    moved = not same_plan(committed.plan, node.internal_plan, vc.semantics)
    return Drift(weakened, added, moved, (committed.semantics, vc.semantics), why)


def view_contract_record(view: IncrementalView) -> Contract:
    versions = view.versions
    bases = _base_tables(view)
    missing = sorted(bases - set(versions))
    if missing:
        raise ValueError(
            f"view {view.name} reads tables without a source ({missing}): a sink needs "
            "source versions to write exactly once; read a table that is not in a table "
            "format through sverify.io.StaticSource(table, name=..., version=...)"
        )
    not_null, checks, unique = _promises(
        view.guarantees, view.not_null, ibis.Schema.from_pyarrow(view.schema)
    )
    return Contract(
        node=view.name,
        plan=view.digest,
        sources=versions,
        epoch=sum(versions.values()),
        not_null=not_null,
        checks=checks,
        unique=unique,
        digests=view.pipeline.digests(view.name),
        cursors=_cursors(view, versions),
        table_ids=_table_ids(view, versions),
        fingerprints=_fingerprints(view, versions),
        conditions=view.set_aside()[0],
        semantics=view.semantics,
        engine=(rt := _plugins.runtime(view.engine))["engine"],
        engine_version=rt["engine_version"],
        sverify=rt["sverify"],
        package=rt["package"],
        retention=_retention(view),
    )


def _retention(view: IncrementalView) -> dict[str, Any] | None:
    """`Contract.retention` for `view`: its bucket column and the start of the
    last bucket final at the watermark, where it drops final buckets."""
    spec = view.retention
    if spec is None or not view._retires():
        # It keeps every bucket. What an earlier view dropped into the sink
        # stays recorded, whatever changed since (#5136).
        past = view.past_retention
        if past is not None and (past["final_through"] is not None or past["expired"] != 0):
            return past
        late = view.lateness_on
        if late is None or not any(s.keeps_retired for s in view._sinks):
            return None
        return {"column": late, "final_through": None, "expired": 0}
    cutoff = spec.cutoff(view.pipeline.latest.get((spec.table, spec.ts)))
    # Nothing retired yet: the state holds every bucket, and one is final only
    # if it starts at or before the cutoff. A filter over the groups may have
    # left a final bucket out, so there the cutoff alone names it (#5172).
    if (
        cutoff is not None
        and not spec.filtered
        and not view.retired_rows
        and not through(arrow_of(view.state), spec.column, cutoff).num_rows
    ):
        cutoff = None
    last = None if cutoff is None else spec.start(cutoff).isoformat()
    out = {"column": spec.column, "final_through": last, "expired": view.expired_rows}
    if view.unchecked_since is not None:
        out["unchecked_since"] = view.unchecked_since
    return out


def _cursors(view: IncrementalView, versions: Mapping[str, int]) -> dict[str, Any]:
    """The JSON form of the cursor of every source of `view` whose cursors
    last (`sverify.io.Source._cursor_at`), at the version `view` is at."""
    out = {}
    for t, n in versions.items():
        at = getattr(view.pipeline.sources.get(t), "_cursor_at", None)
        if at is None:
            continue
        value = at(n)
        if value is not UNRECORDED and (data := cursor_json(value)) is not UNRECORDED:
            out[t] = data
    return out


def same_table(was: str, now: str) -> bool:
    """Whether two ids (`_TableSource._table_id`) are of one table read by one
    `where`: they differ at most in the field ids an Iceberg id adds."""

    def bare(table_id: str) -> str:
        head, fields, rest = table_id.partition(" fields ")
        if not fields or " " in head:  # none, or the word is in the `where`
            return table_id
        return head + rest[json.JSONDecoder().raw_decode(rest)[1] :]

    return bare(was) == bare(now)


def _table_ids(view: IncrementalView, versions: Mapping[str, int]) -> dict[str, str]:
    """The id of every source table of `view` that has one
    (`_TableSource._table_id`), at the version `view` is at."""
    out: dict[str, str] = {}
    for t, n in versions.items():
        src = view.pipeline.sources.get(t)
        if not isinstance(src, _TableSource):
            continue
        # The id the pipeline read, not the one this object remembers last: another
        # node over it may have read the table created again since (#5729).
        read = view.pipeline.table_ids.get(t)
        table_id = src._named(read) if read is not None else src._table_id(n)
        if table_id is not None:
            out[t] = table_id
    return out


def _fingerprints(view: IncrementalView, versions: Mapping[str, int]) -> dict[str, str]:
    """What identifies every source of `view` without a table id that names
    its place (`Source._fingerprint`)."""
    out: dict[str, str] = {}
    for t in versions:
        src = view.pipeline.sources.get(t)
        fp = None if isinstance(src, _TableSource) else getattr(src, "_fingerprint", None)
        if fp is not None and (value := fp()) is not None:
            out[t] = value
    return out


@dataclass(frozen=True)
class LastRecord[C, R]:
    """The newest commit of a table that carries a sverify record, as
    `last_record` finds it walking back from the latest."""

    record: R | None
    """What that commit recorded, or None if no commit walked has one."""
    walked: list[C]
    """The commits walked, newest first, ending with that one."""
    kept: bool
    """Whether every commit newer than it keeps what it recorded."""


def last_record[C, R](
    commits: Iterable[C],
    record: Callable[[C], R | None],
    keeps: Callable[[C], bool],
    *,
    stop: bool = False,
) -> LastRecord[C, R]:
    """Walk `commits`, newest first, back to the first one whose `record`
    is not None, noting whether every commit before it `keeps` the state it
    recorded (changes no rows: a compaction, a vacuum, a property). With
    `stop`, give up at the first commit that does not.

    The one walk of a sink's history: Delta's commit log (`DeltaSource`,
    `DeltaSink.maintain`) and Iceberg's snapshot ancestry (`IcebergSource`,
    `IcebergSink`)."""
    walked: list[C] = []
    kept = True
    for c in commits:
        walked.append(c)
        if (r := record(c)) is not None:
            return LastRecord(r, walked, kept)
        if not keeps(c):
            kept = False
            if stop:
                break
    return LastRecord(None, walked, kept)


def other_tables(
    committed: Contract,
    contract: Contract,
    local: Collection[str] = (),
    gone: Callable[[str, int], bool] = lambda t, n: False,
) -> list[str]:
    """The sources of `contract` that are not the tables `committed` was
    computed from: their table id changed, or, where the ids do not tell
    (one side records none), their version went down (a table's versions
    only grow, so a lower one is another table, dropped and created again).
    Then the sink's rows are not a state of these inputs, whatever the
    epochs say. With the same id on both sides, a lower version is
    the same table: this refresh is behind the record, and the sink holds a
    later state, which is not written over; unless `gone(t, recorded)` says
    the table no longer holds the recorded version (rolled back, ruling
    515): then the sink holds a state the source gave up. A source in `local` cannot
    restore and numbers its reads per process, so a lower version says
    nothing there: the writer numbers it above the record instead
    (`Sink._commit`), and never writes an epoch below it (#4322)."""
    out = []
    for t, n in contract.sources.items():
        was, now = committed.table_ids.get(t), contract.table_ids.get(t)
        if was is not None and now is not None:
            recorded = committed.sources.get(t, n)
            if was != now or (n < recorded and gone(t, recorded)):
                out.append(t)
        elif t not in local and n < committed.sources.get(t, n):
            digest = contract.digests.get(t)
            if digest is None or digest != committed.digests.get(t):
                out.append(t)
    return sorted(out)


def rolled_back(source: object, version: int) -> bool:
    """Whether `source`, a table source, no longer holds `version`: rolled
    back below it under the same id (`_TableSource._gone`, ruling 515). Other
    sources hold every version they read."""
    return isinstance(source, _TableSource) and source._gone(version)


def check_same_sources(uri: str, committed: Contract, contract: Contract) -> None:
    """Refuse a commit over a state computed from another source. Under one
    source name, the two records read different sources where

    * both fingerprint it and the fingerprints differ, or
    * one records a table id and the other none: a table is not a source
      that has no id, and versions say nothing about which is ahead.

    A record written before `sverify` was recorded may predate table ids, so
    its missing id does not tell; the versions decide there, as `other_tables`
    has them. Where neither side has an id or a fingerprint, they decide too.
    """

    def named(c: Contract, t: str) -> str | None:
        if (table_id := c.table_ids.get(t)) is not None:
            return f"the table with id {table_id}"
        return c.fingerprints.get(t)

    for t in sorted(contract.sources.keys() & committed.sources.keys()):
        was, now = named(committed, t), named(contract, t)
        was_id, now_id = committed.table_ids.get(t), contract.table_ids.get(t)
        fingerprints = committed.fingerprints.get(t), contract.fingerprints.get(t)
        by_fingerprint = None not in fingerprints and fingerprints[0] != fingerprints[1]
        by_id = (was_id is None) != (now_id is None) and (
            was_id is not None or committed.sverify is not None
        )
        if by_fingerprint or by_id:
            raise ValueError(
                f"{uri} holds a state of `{committed.node}` computed from the source "
                f"`{t}` as {was or 'a source with no table id'} (plan {committed.plan[:8]}), "
                f"and this node reads `{t}` as {now or 'a source with no table id'}. "
                "Two writers with one app_id read different sources under one name; "
                "versions cannot tell which is ahead, so nothing is written. Write to a "
                "sink of its own, or give the writers different app_ids and names."
            )


def check_same_state(uri: str, committed: Contract | None, contract: Contract) -> None:
    """A sink skips a state whose epoch it has committed; that is only right
    if the static tables were the same then."""
    if committed is not None and committed.epoch == contract.epoch:
        changed = sorted(
            t
            for t in committed.digests.keys() | contract.digests.keys()
            if committed.digests.get(t) != contract.digests.get(t)
        )
        if changed:
            raise ValueError(
                f"{uri} has a commit at epoch {contract.epoch} from other contents of "
                f"{changed}: give the changed static table a new version"
            )


def _base_tables(view: IncrementalView) -> set[str]:
    views = view.pipeline.views
    out: set[str] = set()
    for t in view.tables:
        out |= _base_tables(views[t]) if t in views else {t}
    return out


def sink_schema(view: IncrementalView, not_null: Iterable[str]) -> pa.Schema:
    keep = set(not_null)
    return pa.schema([f.with_nullable(f.name not in keep) for f in view.schema])


IDS_KEPT = 64
"""Versions whose table id a `_TableSource` remembers."""


_READING: ContextVar[dict[str, str | None] | None] = ContextVar("sverify_reading", default=None)
"""The id a caller read, and the id it reads now (`_TableSource.reading`)."""


class _TableSource(Pipeable, ABC):
    """What `DeltaSource` and `IcebergSource` share: the restriction to a
    predicate (`where`, `_restricted`), the files it prunes (`_keep`), the
    facts of the files read (`_facts_of`), the table id at each version read
    (`_table_id`, #516, #533), and the snapshot a refresh reads when no
    change is available (`_full`).

    Subclasses implement `VersionedSource` and `_id_at`, and set `_hi_slack`
    where the format's upper bounds are truncated."""

    _hi_slack = timedelta(0)
    """How far a value may lie above a file's upper bound (`stats_facts`)."""

    _forgets: ClassVar[bool] = False  # its snapshots and its deletes say what left

    def __init__(self, name: str, where: str | None, schema: pa.Schema | None = None):
        if where is not None:
            refuse_row_dependent(where, name)
        self.name, self.where = name, where
        self._given = where
        """The caller's `where`, without a view's implied predicate
        (`_restricted`): the part of the source's identity a sink records."""
        self._declared = schema
        """The schema the caller declared: `schema()` answers with it, without
        opening the table; every read checks the table still has it."""
        self.implied: str | None = None
        """The predicate a node's view implies on this table, if the source
        reads only the rows that pass it (`_restricted`)."""
        self.skipped: list[str] = []
        """The files the last snapshot did not read."""
        self._kept: dict[tuple[str, str], tuple[Mapping[str, ColumnStats], bool]] = {}
        # Whether `where` may hold in a file, by path and schema, with the
        # statistics that decided it: they are proved about once.
        self._ids: dict[int, str] = {}
        # The table id at each version read: a table dropped and created
        # again at the same place has a new one (#516, #533).

    @abstractmethod
    def schema(self) -> pa.Schema:
        """The table's schema: the one declared (`schema=`) without opening the
        table, else the table's current one."""

    def _verify_declared(self, actual: pa.Schema) -> None:
        """Raise `SchemaError` if the table's schema is not the declared one:
        names and types (a table read as `large_string` is `string`), and no
        column declared NOT NULL is nullable in the table."""
        if self._declared is None:
            return
        from sverify.engine import plain_schema
        from sverify.incremental import SchemaError

        want = {f.name: f for f in plain_schema(self._declared)}
        got = {f.name: f for f in plain_schema(actual)}
        diff = [f"missing {c}" for c in want.keys() - got.keys()]
        diff += [f"unexpected {c}" for c in got.keys() - want.keys()]
        for c in want.keys() & got.keys():
            if want[c].type != got[c].type:
                diff.append(f"{c}: declared {want[c].type}, table {got[c].type}")
            elif not want[c].nullable and got[c].nullable:
                # A proof may take "never NULL" from the declaration; a table
                # that allows NULLs does not promise it. (Declared nullable
                # over a NOT NULL column is the weaker claim, and fine.)
                diff.append(f"{c}: declared NOT NULL, table nullable")
        if not diff:
            return
        raise SchemaError(
            f"{self.name}: the table's schema is not the one declared with schema=: "
            + "; ".join(sorted(diff))
            + "; update schema= to the table's schema, or restore the table's columns"
        )

    @abstractmethod
    def latest(self) -> int: ...

    @abstractmethod
    def snapshot(self, version: int | None = None) -> Snapshot: ...

    @abstractmethod
    def _recorded_rows(self) -> pa.Table | None:
        """The table as sverify's last commit left it, in the columns it
        wrote; None without one."""

    @abstractmethod
    def _last_change(self) -> str:
        """The newest commit after sverify's last one that may have changed
        rows, for a message: its version, operation and time."""

    @abstractmethod
    def changes(self, since: int, until: int | None = None) -> SourceBatch: ...

    @abstractmethod
    def _id_at(self, version: int | None) -> str | None:
        """The id of the table at `version` (default: the latest), read from
        the table; may raise if there is no table at `version`."""

    def _seen(self, version: int, table_id: str) -> None:
        """Remember the id of the table read at `version`."""
        if len(self._ids) >= IDS_KEPT:
            del self._ids[min(self._ids)]
        self._ids[version] = table_id

    def _table_id(self, version: int | None = None, *, live: bool = False) -> str | None:
        """The id of the table read at `version` (default: the latest), for
        a sink to record with the version (`Contract.table_ids`); None if
        there is no table at `version`. With the caller's `where`, the id
        names it: the rows of another `where` are another source's (#3752).
        A view's implied predicate (#81) is left out: the plan, which the
        sink records too, determines it. `live` reads the table now, not the id
        remembered when this process read the version: the table behind a source
        object may have been dropped and created again since (G2, #5697)."""
        if version is not None and version in self._ids and not live:
            table_id: str | None = self._ids[version]
        else:
            try:
                table_id = self._id_at(version)
            except Exception:  # noqa: BLE001 - no such table or version
                return None
        return None if table_id is None else self._named(table_id)

    def _named(self, table_id: str) -> str:
        """`table_id` with the caller's `where`, which names the rows read."""
        return table_id if self._given is None else f"{table_id} where {self._given}"

    def _gone(self, version: int) -> bool:
        """Whether the table no longer holds `version`, which a sink
        recorded: rolled back below it under the same id (ruling 515). Read
        from the table's current history; an error reading it is raised. A
        format without rollback answers False."""
        return False

    @contextmanager
    def _reading(self, was: str | None) -> Iterator[dict[str, str | None]]:
        """Within it, `changes` compares the id the caller read at `since`
        (`was`) with the table's now, and tells the id it read now (`"id"`).
        This object remembers the last read only, which another node over it
        may have made (#5729); the context is the calling thread's."""
        box: dict[str, str | None] = {"was": was, "id": None}
        token = _READING.set(box)
        try:
            yield box
        finally:
            _READING.reset(token)

    def _other_table(self, since: int, now: str) -> str | None:
        """The id of the table read at `since`, if it is not `now`: the
        table was dropped and created again since (#516, #533)."""
        box = _READING.get()
        if box is not None:
            box["id"] = now
        was = (box or {}).get("was") or self._ids.get(since)
        return was if was is not None and was != now else None

    def _restricted(self, implied: str) -> Self:
        """A copy that reads only the rows that also pass `implied`, a
        predicate a node's view implies on this table (#81): the view gives
        the same result on them (`Rel.need_eval` in
        `analysis/Sverify/Analysis/Implied.lean`), and files whose statistics rule it
        out are skipped."""
        out = copy.copy(self)
        out.where = implied if self.where is None else f"({self.where}) AND ({implied})"
        out.implied = implied
        out.skipped, out._kept = [], {}
        return out

    def _keep(
        self,
        files: Mapping[str, Mapping[str, ColumnStats]],
        schema: pa.Schema,
        *,
        record: bool = True,
    ) -> set[str]:
        """The files (by path, with their statistics) that may hold rows
        passing `where` (`prune`); with `record`, records the others in
        `skipped`."""
        if self.where is None:
            return set(files)
        key = str(schema)
        # A decision holds for the statistics it was made from: a table created
        # again may give another file the same path (#5730), and a renamed Iceberg
        # column another field the same name (#5732).
        known = {p: k[0] for p in files if (k := self._kept.get((p, key))) is not None}
        new = {p: s for p, s in files.items() if p not in known or known[p] != s}
        if new:
            kept = prune(new, schema, self.where, hi_slack=self._hi_slack)
            self._kept.update({(p, key): (s, p in kept) for p, s in new.items()})
        keep = {p for p in files if self._kept[(p, key)][1]}
        if record:
            self.skipped = sorted(set(files) - keep)
        return keep

    def _facts_of(
        self,
        table_facts: list[Fact],
        files: Sequence[Mapping[str, ColumnStats]],
        schema: pa.Schema,
        source: str,
    ) -> list[Fact]:
        """The facts about every row read: the table's own (`table_facts`),
        those of the statistics of `files`, their row count, and `where`."""
        filtered = [] if self.where is None else [Fact(self.where, FILTER, trusted=False)]
        if (why := contradiction(table_facts, files, schema, source)) is not None:
            return [Fact("TRUE", source, contradiction=why)]
        return (
            table_facts
            + stats_facts(files, schema, source, hi_slack=self._hi_slack)
            + rows_fact(files, source)
            + filtered
        )

    @staticmethod
    def _full(
        since: int, end: int, rows: pa.Table, reason: str, facts: list[Fact], schema: pa.Schema
    ) -> SourceBatch:
        """The snapshot `rows` at `end`, where no change from `since` is
        available (`reason`)."""
        return SourceBatch.from_snapshot(
            since, end, rows, why=reason, snapshot_facts=facts, schema=schema
        )
