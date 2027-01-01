"""Random queries with Lean's semantics as the oracle (SQLancer-style).

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

A Hypothesis strategy draws well-typed SQL queries over two tables (`t`
with integer, double, string, boolean and timestamp columns, `u` with an
integer and a string), joins among them chained up to three deep, and random
rows for them, NULLs included: a few rows, or one time in four 64 to 256 of
`t` over a few keys. Each query
is DuckDB's SQL and goes through the real producer (sverify's lift,
`sverify.sql_lift`), and `check` compares:

1. `rows`: if the checker accepts the plan, Lean's rows (`Rel.eval` on the
   plan with the tables inlined) equal DuckDB's on the SQL as bags, and those of the
   engines (`ENGINES`, or `--engine spark`) on the plan Lean writes back out,
   run as `Report.run` runs it (without an ORDER BY, as a bag); integers and
   timestamps exactly, doubles approximately (Lean prints six decimals). An
   engine refusing the plan is skipped (`check(refusals=True)` makes it a
   finding). An `ORDER BY` over every output column also fixes
   the order. Types: an engine's result has the types `Report.output`
   declares, the reference's (`types:<engine>`), and DuckDB's SQL has the
   types the lift declares (`types:lift`).
2. `runtime`: where DuckDB or Lean raises, `verify` reports a possible
   runtime error of the raise's kind.
3. `ensures`: a postcondition `verify` proves (from a precondition the
   generated input meets) holds on every output row of DuckDB.
4. `portable`: under the default semantics, `Report.run` gives Lean's rows on each
   engine or raises an issue it names. The oracles above verify with DuckDB's semantics,
   whose plans are written differently: a sum of doubles, say (#6056).
5. `tlp`: ternary logic partitioning against Lean: the rows of a query are
   those where a predicate is TRUE, FALSE and NULL, together.

A query outside the model (the producer or the checker refuses it) is not a
finding. `python -m sverify_dev.fuzz` runs a budget of random queries and prints
each distinct, shrunk disagreement; `tests/test_fuzz.py` runs a small budget.

This module needs Hypothesis, which only the `dev` group installs.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import functools
import json
import math
import os
import random
import re
import time
import warnings
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import Any, NotRequired, TypedDict

import ibis
import pyarrow as pa
import sqlglot
from hypothesis import HealthCheck, find, settings
from hypothesis import strategies as st
from hypothesis.errors import Flaky, NoSuchExample
from sqlglot import exp

from sverify._checker import CheckerMemoryError
from sverify._lean_eval import (
    EPOCH,
    LeanRaised,
    inline_tables,
    lean_assumed,
    lean_may_raise,
    lean_raises,
    lean_values,
)
from sverify._lean_tables import export, issue_name
from sverify.contracts import verify
from sverify.engine import (
    ENGINES,
    Connection,
    _run_plan,
    connect,
    lift_sql_plan,
    plain_schema,
    run_checker,
    written_plan,
)
from sverify.engines import Lifted
from sverify.errors import PreconditionError, UnsupportedError
from sverify.report import Report, _finite
from sverify.routes import RouteError, UnverifiedRunWarning
from sverify.testing import duckdb_sql
from sverify_dev.checked import _kinds, _named, checked, tag_of

INT, DOUBLE, STRING, BOOL, TS = "int", "double", "string", "bool", "ts"
DEC, DATE = "decimal", "date"
IBIS_TYPES = {
    INT: "int64",
    DOUBLE: "float64",
    STRING: "string",
    BOOL: "boolean",
    TS: "timestamp",
    DEC: "decimal(10, 2)",
    DATE: "date",
}

TABLES: dict[str, dict[str, str]] = {
    "t": {"i": INT, "j": INT, "d": DOUBLE, "s": STRING, "b": BOOL, "ts": TS},
    "u": {"k": INT, "v": STRING},
    "w": {"n": INT, "m": DEC, "dt": DATE},
}
SCHEMAS = {
    name: ibis.schema({c: IBIS_TYPES[ty] for c, ty in cols.items()})
    for name, cols in TABLES.items()
}

#: The semantics each query is lifted, verified and reported under: DuckDB's,
#: as the queries are DuckDB's SQL and DuckDB is the oracle. The report an
#: oracle reads must be of the plan it runs: the reference lifts `AVG` of
#: integers as a mean of doubles, DuckDB's as an exact `SUM` and `COUNT`,
#: whose written plan checks the `SUM` (#4147).
SEMANTICS = "duckdb"

Scope = dict[str, str]
"""Column name to type, for the relation an expression is over."""


# --- data ------------------------------------------------------------------

#: The 64-bit integer bounds and the 32-bit ones. An operation on them leaves
#: its type, where the reference raises (`overflow`, `SUM overflow`).
INT_EDGES = [2**63 - 1, -(2**63), 2**31 - 1, -(2**31)]

POOLS: dict[str, list[Any]] = {
    INT: [*range(-3, 4), *INT_EDGES],
    # Both zeros, the specials, values near the largest double and a subnormal.
    DOUBLE: [0.0, -0.0, -0.5, 1.5, 2.0, -3.25, 1.7e308, -1.7e308, 5e-324]
    + [math.inf, -math.inf, math.nan],
    STRING: ["", "a", "b", "ab", "B", "a b"],
    BOOL: [False, True],
    TS: [dt.datetime(2024, 1, 1), dt.datetime(2024, 1, 1, 12), EPOCH],
    # The largest and smallest DECIMAL(10, 2).
    DEC: [Decimal(x) for x in ("0.00", "-0.50", "1.25", "99999999.99", "-99999999.99")],
    DATE: [dt.date(2024, 1, 1), dt.date(2024, 2, 29), EPOCH.date()],
}
"""Each type's values, NULL besides."""
VALUES = {
    INT: st.one_of(st.none(), st.integers(-3, 3), st.sampled_from(INT_EDGES)),
    BOOL: st.one_of(st.none(), st.booleans()),
    **{
        ty: st.one_of(st.none(), st.sampled_from(POOLS[ty]))
        for ty in (DOUBLE, STRING, TS, DEC, DATE)
    },
}


@st.composite
def rows_of(draw: st.DrawFn, name: str) -> list[tuple]:
    """Up to six rows of table `name`, empty one time in eight, so most cases
    read rows. Shrinks to the empty table."""
    least = 0 if draw(st.integers(0, 7)) == 0 else 1
    row = st.tuples(*(VALUES[ty] for ty in TABLES[name].values()))
    return draw(st.lists(row, min_size=least, max_size=6))


#: The rows of `t` and `u` in a wide case: many rows over a few keys, so a
#: join matches each row many times.
WIDE_ROWS = {"t": (64, 256), "u": (2, 8), "w": (2, 8)}


@st.composite
def wide_tables(draw: st.DrawFn) -> dict[str, list[tuple]]:
    """Tables of `WIDE_ROWS` rows, each value from its type's pool or NULL,
    drawn from one seed: Hypothesis's own lists of that size outgrow its
    buffer. They shrink to fewer rows, not to simpler ones."""
    rng = random.Random(draw(st.integers(0, 2**32 - 1)))
    out = {}
    for name, (lo, hi) in WIDE_ROWS.items():
        n = draw(st.integers(lo, hi))
        pools = [[None, *POOLS[ty]] for ty in TABLES[name].values()]
        out[name] = [tuple(rng.choice(p) for p in pools) for _ in range(n)]
    return out


@st.composite
def tables(draw: st.DrawFn) -> dict[str, list[tuple]]:
    """Tables for a case: small ones, and one time in four wide ones
    (`wide_tables`). A finding shrinks towards the small ones."""
    if draw(st.integers(0, 3)) == 3:
        return draw(wide_tables())
    return draw(st.fixed_dictionaries({name: rows_of(name) for name in TABLES}))


# --- expressions -------------------------------------------------------------

LITERALS: dict[str, st.SearchStrategy[str]] = {
    INT: st.sampled_from(
        ["0", "1", "2", "-1", "3", "2147483647", "9223372036854775807", "CAST(NULL AS BIGINT)"]
    ),
    # DuckDB reads `1.5` as a DECIMAL.
    DOUBLE: st.sampled_from(
        [
            "0.0::DOUBLE",
            "-0.0::DOUBLE",
            "1.5::DOUBLE",
            "-2.0::DOUBLE",
            "0.25::DOUBLE",
            "1.7e308::DOUBLE",
            "CAST(NULL AS DOUBLE)",
        ]
    ),
    STRING: st.sampled_from(["''", "'a'", "'b'", "'ab'", "CAST(NULL AS VARCHAR)"]),
    BOOL: st.sampled_from(["TRUE", "FALSE", "CAST(NULL AS BOOLEAN)"]),
    TS: st.sampled_from(["TIMESTAMP '2024-01-01 00:00:00'", "TIMESTAMP '2024-01-01 06:00:00'"]),
    DEC: st.sampled_from([f"CAST({x} AS DECIMAL(10, 2))" for x in ("1.25", "0", "NULL")]),
    DATE: st.sampled_from(["DATE '2024-01-01'", "DATE '1970-01-01'", "CAST(NULL AS DATE)"]),
}


@st.composite
def literal_case(draw: st.DrawFn, scope: Scope, ty: str, depth: int = 1) -> str:
    """A `CASE` of literals and NULLs, some of them such a `CASE` again: no branch
    has a column to take the type from (#5262). A nested one may be all NULLs."""
    leaf = st.one_of(LITERALS[ty], st.just("NULL"), st.just("2147483647"))
    branches = draw(st.lists(leaf, min_size=1, max_size=3))
    if depth > 0:
        if draw(st.booleans()):
            nested = draw(literal_case(scope, ty, depth - 1))
            branches.insert(draw(st.integers(0, len(branches))), f"({nested})")
        branches.insert(draw(st.integers(0, len(branches))), draw(LITERALS[ty]))
    last = [f"ELSE {branches.pop()}"] if len(branches) > 1 and draw(st.booleans()) else []
    whens = [f"WHEN {draw(expr(scope, BOOL, 0))} THEN {b}" for b in branches]
    return " ".join(["CASE", *whens, *last, "END"])


@st.composite
def expr(draw: st.DrawFn, scope: Scope, ty: str, depth: int = 2) -> str:
    """A SQL expression of type `ty` over the columns in `scope`."""
    cols = [c for c, t in scope.items() if t == ty]
    leaves = [st.sampled_from(cols)] if cols else []
    leaves.append(LITERALS[ty])
    if depth <= 0 or draw(st.integers(0, 3)) == 0:
        return draw(st.one_of(*leaves))

    def sub(t: str = ty) -> str:
        return draw(expr(scope, t, depth - 1))

    kind = draw(st.sampled_from(_KINDS[ty]))
    match kind:
        case "arith":
            # DuckDB's `/` divides as doubles; `//` divides integers.
            op = draw(st.sampled_from(["+", "-", "*", "/", "%"]))
            op = "//" if op == "/" and ty == INT else op
            return f"({sub()} {op} {sub()})"
        case "neg":
            return f"(- {sub()})"
        case "abs":
            return f"abs({sub()})"
        case "case":
            return f"CASE WHEN {sub(BOOL)} THEN {sub()} ELSE {sub()} END"
        case "literal_case":
            # Beside a small literal or a column, where it overflows an INTEGER.
            value = draw(literal_case(scope, ty))
            return f"({value} + {draw(expr(scope, ty, 0))})" if draw(st.booleans()) else value
        case "coalesce":
            return f"COALESCE({sub()}, {sub()})"
        case "nullif":
            return f"NULLIF({sub()}, {sub()})"
        case "length":
            return f"CAST(length({sub(STRING)}) AS BIGINT)"
        case "cast_int":
            return f"CAST({sub(INT)} AS DOUBLE)"
        case "unary_str":
            fn = draw(st.sampled_from(["upper", "lower", "trim", "ltrim", "rtrim"]))
            return f"{fn}({sub()})"
        case "concat":
            return f"({sub()} || {sub()})"
        case "substr":
            return f"substr({sub()}, {draw(st.integers(0, 3))}, {draw(st.integers(0, 3))})"
        case "cmp":
            t = draw(st.sampled_from([INT, INT, DOUBLE, STRING, BOOL, TS, DEC, DATE]))
            ops = ["=", "<>", "IS DISTINCT FROM"]
            # String ordering is not fuzzed yet.
            ops += [] if t == STRING else ["<", "<=", ">", ">="]
            op = draw(st.sampled_from(ops))
            return f"({sub(t)} {op} {sub(t)})"
        case "logic":
            return f"({sub()} {draw(st.sampled_from(['AND', 'OR']))} {sub()})"
        case "not":
            return f"(NOT {sub()})"
        case "isnull":
            t = draw(st.sampled_from([INT, DOUBLE, STRING, BOOL, TS, DEC, DATE]))
            return f"({sub(t)} IS {draw(st.sampled_from(['', 'NOT ']))}NULL)"
        case "in":
            t = draw(st.sampled_from([INT, STRING]))
            items = draw(st.lists(LITERALS[t], min_size=1, max_size=3))
            neg = draw(st.sampled_from(["", "NOT "]))
            return f"({sub(t)} {neg}IN ({', '.join(items)}))"
        case "between":
            return f"({sub(INT)} BETWEEN {sub(INT)} AND {sub(INT)})"
        case "like":
            pattern = draw(st.sampled_from(["'a%'", "'%b'", "'_'", "'%'", "'a_b'"]))
            return f"({sub(STRING)} LIKE {pattern})"
    raise AssertionError(kind)


_KINDS = {
    INT: ["arith", "neg", "abs", "case", "literal_case", "coalesce", "nullif", "length"],
    DOUBLE: ["arith", "neg", "abs", "case", "coalesce", "cast_int"],
    STRING: ["unary_str", "concat", "substr", "case", "coalesce"],
    BOOL: ["cmp", "cmp", "logic", "not", "isnull", "in", "between", "like", "case"],
    TS: ["case", "coalesce"],
    DEC: ["neg", "abs", "case", "coalesce"],
    DATE: ["case", "coalesce"],
}


# --- queries -------------------------------------------------------------------


@dataclass(frozen=True)
class Query:
    sql: str
    out: Scope
    """Output column name to type."""
    ordered: bool = False
    """`ORDER BY` every output column: the order is fixed, not just the bag."""
    base: str | None = None
    """For `tlp`: the query as `SELECT * FROM (<from>) AS q`, without WHERE,
    whose rows the predicate `tlp_pred` partitions."""
    tlp_pred: str | None = None


@st.composite
def source(draw: st.DrawFn) -> tuple[str, Scope]:
    """A FROM item, aliased `q`, and its columns: one time in three with one or two
    steps between the tables and the query (`step`, #6053)."""
    src, scope = draw(first_source())
    for _ in range(draw(st.sampled_from([0, 0, 0, 0, 1, 2]))):
        src, scope = draw(step(src, scope))
    return src, scope


#: The constants of a step's columns. A sum of these doubles is exact in any order, so the
#: oracles need no slack for it (`sum_slack` reads the tables' doubles alone).
CONSTANTS = LITERALS | {
    DOUBLE: st.sampled_from([f"{x}::DOUBLE" for x in ("0.25", "1.5", "-2.0", "4.0", "NULL")])
}


@st.composite
def step(draw: st.DrawFn, src: str, scope: Scope) -> tuple[str, Scope]:
    """`src` with one or two more columns, which hold a constant or a computed value
    that the next step reads: of the step itself, of a joined row, of the side that a
    `LEFT JOIN` pads, or of both inputs of a `UNION ALL`. No computed double: its sum
    would depend on the order, which `sum_slack` can't bound."""
    first = sum(c.startswith("z") for c in scope)
    types = draw(st.lists(st.sampled_from([DOUBLE, *CONSTANTS]), min_size=1, max_size=2))
    new = {f"z{first + i}": ty for i, ty in enumerate(types)}
    kept, integers = ", ".join(f"q.{c}" for c in scope), [c for c, t in scope.items() if t == INT]
    how = draw(st.sampled_from(["column", "computed", "union", "joined", "padded"]))

    def columns() -> str:
        def value(ty: str) -> str:
            computed = how == "computed" and ty != DOUBLE
            return draw(expr(scope, ty, 1) if computed else CONSTANTS[ty])

        return ", ".join(f"{value(ty)} AS {c}" for c, ty in new.items())

    out = scope | new
    if how in ("joined", "padded"):
        join = f"CROSS JOIN (SELECT {columns()}) AS z"
        if how == "padded":
            on = f"q.{draw(st.sampled_from(integers))} = z.one"
            join = f"LEFT JOIN (SELECT {columns()}, 1 AS one) AS z ON {on}"
        return f"(SELECT {kept}, {', '.join(f'z.{c}' for c in new)} FROM {src} {join}) AS q", out
    one = f"SELECT {kept}, {columns()} FROM {src}"
    both = f" UNION ALL SELECT {kept}, {columns()} FROM {src}" if how == "union" else ""
    return f"({one}{both}) AS q", out


@st.composite
def first_source(draw: st.DrawFn) -> tuple[str, Scope]:
    """A FROM item over the tables themselves, aliased `q`, and its columns."""
    kind = draw(st.sampled_from(["t", "t", "u", "w", "join", "chain", "setop"]))
    if kind in ("t", "u", "w"):
        return f"{kind} AS q", dict(TABLES[kind])
    if kind == "join":
        how = draw(st.sampled_from(["JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN"]))
        on = "t.i = u.k"
        if draw(st.booleans()):
            on += f" AND {draw(expr({'t.j': INT, 't.s': STRING, 'u.v': STRING}, BOOL, 1))}"
        cols = "t.i, t.j, t.s, u.k, u.v"
        scope = {"i": INT, "j": INT, "s": STRING, "k": INT, "v": STRING}
        return f"(SELECT {cols} FROM t {how} u ON {on}) AS q", scope
    if kind == "chain":
        # `t` joined to `u` and then to `u` again, once or twice (#3072: a
        # third chained left join put values on the wrong rows). Each later
        # join matches on a key of an earlier input.
        hows = ["JOIN", "LEFT JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN"]
        joins = f"t {draw(st.sampled_from(hows))} u ON t.i = u.k"
        cols = "t.i, t.j, t.s, u.k, u.v"
        scope = {"i": INT, "j": INT, "s": STRING, "k": INT, "v": STRING}
        for n in range(1, draw(st.integers(2, 3))):
            key = draw(st.sampled_from(["t.i", "t.j", "u.k", *(f"u{m}.k" for m in range(1, n))]))
            joins += f" {draw(st.sampled_from(hows))} u AS u{n} ON {key} = u{n}.k"
            cols += f", u{n}.v AS w{n}"
            scope[f"w{n}"] = STRING
        return f"(SELECT {cols} FROM {joins}) AS q", scope
    op = draw(st.sampled_from(["UNION ALL", "UNION", "INTERSECT", "EXCEPT"]))
    left = f"SELECT i AS x, s AS y FROM t WHERE {draw(expr(TABLES['t'], BOOL, 1))}"
    right = f"SELECT k AS x, v AS y FROM u WHERE {draw(expr(TABLES['u'], BOOL, 1))}"
    return f"({left} {op} {right}) AS q", {"x": INT, "y": STRING}


@st.composite
def queries(draw: st.DrawFn) -> Query:
    """A random query over `t` and `u`."""
    src, scope = draw(source())
    where = draw(st.one_of(st.none(), expr(scope, BOOL)))
    where_sql = f" WHERE {where}" if where else ""
    if draw(st.integers(0, 3)) == 0:
        return _aggregate(draw, src, scope, where_sql)
    n = draw(st.integers(1, 3))
    types = [draw(st.sampled_from(sorted(set(scope.values()) | {INT, BOOL}))) for _ in range(n)]
    items = [draw(expr(scope, ty)) for ty in types]
    out = {f"c{i}": ty for i, ty in enumerate(types)}
    select = ", ".join(f"{e} AS c{i}" for i, e in enumerate(items))
    distinct = "DISTINCT " if draw(st.integers(0, 4)) == 0 else ""
    sql = f"SELECT {distinct}{select} FROM {src}{where_sql}"
    if draw(st.integers(0, 3)) == 0:
        dirs = [
            draw(st.sampled_from(["", " DESC", " NULLS FIRST", " DESC NULLS LAST"])) for _ in out
        ]
        sql += " ORDER BY " + ", ".join(f"c{i}{d}" for i, d in enumerate(dirs))
        if draw(st.booleans()):
            sql += f" LIMIT {draw(st.integers(0, 4))}"
        return Query(sql, out, ordered=True)
    base = f"SELECT * FROM {src}"
    return Query(sql, out, base=base, tlp_pred=draw(expr(scope, BOOL)))


def _aggregate(draw: st.DrawFn, src: str, scope: Scope, where_sql: str) -> Query:
    keys = draw(st.lists(st.sampled_from(sorted(scope)), max_size=2, unique=True))
    aggs: list[tuple[str, str]] = []
    # Half of the aggregates over a step read one of its columns.
    earlier = [c for c in scope if c.startswith("z")]
    for _ in range(draw(st.integers(1, 3))):
        col = draw(st.sampled_from(earlier if earlier and draw(st.booleans()) else sorted(scope)))
        ty = scope[col]
        fns = ["COUNT", "MIN", "MAX"]
        fns += ["SUM"] * (3 if col in earlier else 1) if ty in (INT, DOUBLE, DEC) else []
        fns += ["AVG"] if ty == INT else []
        fn = draw(st.sampled_from(fns + ["COUNT(*)"]))
        if fn == "COUNT(*)":
            aggs.append(("COUNT(*)", INT))
        else:
            out_ty = INT if fn == "COUNT" else DOUBLE if fn == "AVG" else ty
            aggs.append((f"{fn}({col})", out_ty))
    items = [(k, scope[k]) for k in keys] + aggs
    out = {f"c{i}": ty for i, (_, ty) in enumerate(items)}
    select = ", ".join(f"{e} AS c{i}" for i, (e, _) in enumerate(items))
    group = f" GROUP BY {', '.join(keys)}" if keys else ""
    having = ""
    if keys and draw(st.integers(0, 3)) == 0:
        having = f" HAVING {aggs[0][0]} IS NOT NULL"
    return Query(f"SELECT {select} FROM {src}{where_sql}{group}{having}", out)


# --- contracts -----------------------------------------------------------------

PRECONDITIONS: dict[str, Callable[[tuple], bool]] = {
    "i IS NOT NULL": lambda r: r[0] is not None,
    "i > 0": lambda r: r[0] is not None and r[0] > 0,
    "i BETWEEN -2 AND 2": lambda r: r[0] is not None and -2 <= r[0] <= 2,
    "s IS NOT NULL": lambda r: r[3] is not None,
    "d >= 0.0": lambda r: r[2] is not None and (r[2] >= 0 or math.isnan(r[2])),
}
"""Preconditions on `t`, as SQL and as a filter on generated rows."""


@st.composite
def postconditions(draw: st.DrawFn, out: Scope) -> str:
    return draw(expr(out, BOOL, 1))


# --- checking ------------------------------------------------------------------


@dataclass
class Finding:
    oracle: str
    """`rows`, `rows:<engine>`, `portable:<engine>`, `types:<engine>`, `types:lift`,
    `runtime`, `ensures` or `tlp`."""
    sql: str
    tables: dict[str, list[tuple]]
    detail: str
    extra: dict[str, Any] = field(default_factory=dict)
    case: tuple | None = field(default=None, repr=False, compare=False)
    """The case `search` found it on (a `cases` or `contract_cases` draw), for
    `to_json` and `replay`."""

    def __str__(self) -> str:
        data = "\n".join(f"  {name}: {rows!r}" for name, rows in self.tables.items() if rows)
        extra = "".join(f"\n{k}: {v}" for k, v in self.extra.items())
        return f"[{self.oracle}] {self.sql}\n{data}{extra}\n{self.detail}"

    def signature(self) -> tuple[str, str]:
        return self.oracle, self.sql


class Refused(Exception):
    """The query is outside the model (the lift or the checker refuses it)."""


#: The kinds of `Issue` a report names.
ISSUE_KINDS = frozenset(i["name"] for i in export("issues"))
ISSUE_CONSTRUCTORS = frozenset(i["ctor"] for i in export("issues"))


def said(error: BaseException) -> str:
    """An engine's error for a finding's `detail`. A Spark error's `repr` says nothing, or only
    which call failed: its message then, or the last `Caused by:` of its Java trace."""
    text = str(error)
    if causes := re.findall(r"^Caused by: (.+)$", text, re.MULTILINE):
        return f"{type(error).__name__}: {causes[-1]}"
    if text and repr(error) == f"{type(error).__name__}()":
        return f"{type(error).__name__}: {text.splitlines()[0]}"
    return repr(error)


def named_issue(error: BaseException) -> str | None:
    """The kind of `Issue` an engine's typed runtime error names (a
    `RuntimeIssue`'s `issue`, or its base class's where its own is finer)."""
    issues = (c.__dict__.get("issue") for c in type(error).__mro__)
    return next((i for i in issues if i in ISSUE_KINDS), None)


def tagged(error: BaseException) -> str | None:
    """The `sverify:` message of a written check's raise, None for an engine's own
    error. A typed raise names its issue instead, and stands for its tag."""
    issue, text = named_issue(error), str(error)
    if issue:
        return f"sverify: {tag_of(issue) or issue}: {text}"
    return text if "sverify:" in text else None


def _norm(v: object) -> object:
    """A value as Lean prints it: timestamps are microseconds, doubles floats."""
    if isinstance(v, dt.datetime):
        return (v.replace(tzinfo=None) - EPOCH) // dt.timedelta(microseconds=1)
    if isinstance(v, dt.date):
        return (v - EPOCH.date()).days
    return v


def _key(v: object) -> tuple:
    if v is None:
        return (0,)
    if isinstance(v, bool):
        return (1, v)
    if isinstance(v, int | float):
        if isinstance(v, float) and math.isnan(v):
            return (3,)
        # Integers that round to one double still sort apart.
        return (2, round(float(v), 4), v if isinstance(v, int) else 0)
    return (4, str(v))


def _row_key(row: tuple) -> tuple:
    """Rows sort by what is exact first, so that a double that differs a little
    does not pair a row with another group's."""
    keys = tuple(map(_key, row))
    return tuple(k for k, v in zip(keys, row, strict=True) if not isinstance(v, float)), keys


def _same(a: object, b: object, slack: float = 0.0) -> bool:
    if a is None or b is None:
        return a is b
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, int) and isinstance(b, int):
        # Integers, and timestamps as microseconds (`_norm`), exactly.
        return a == b
    if isinstance(a, int | float) and isinstance(b, int | float):
        if isinstance(a, float) and math.isnan(a) or isinstance(b, float) and math.isnan(b):
            return isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b)
        if math.isinf(a) or math.isinf(b):
            return a == b
        # Lean prints doubles with six decimals.
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=max(1e-6, slack))
    return a == b


def _cells(
    got: Sequence[tuple], expected: Sequence[tuple], ordered: bool
) -> list[tuple[int, object, object]] | None:
    """The values two results pair up, each with its column's index, rows as bags
    (or as lists if `ordered`), or None where their shapes differ."""
    got = [tuple(map(_norm, r)) for r in got]
    expected = [tuple(map(_norm, r)) for r in expected]
    if not ordered:
        got, expected = sorted(got, key=_row_key), sorted(expected, key=_row_key)
    if [*map(len, got)] != [*map(len, expected)]:
        return None
    return [
        (i, x, y)
        for a, b in zip(got, expected, strict=True)
        for i, (x, y) in enumerate(zip(a, b, strict=True))
    ]


def same_rows(got: Sequence[tuple], expected: Sequence[tuple], ordered: bool = False) -> bool:
    """Equal as bags (or as lists if `ordered`): integers and timestamps
    exactly, doubles approximately."""
    cells = _cells(got, expected, ordered)
    return cells is not None and all(_same(a, b) for _, a, b in cells)


def open_choices(sql: str) -> frozenset[str]:
    """What the query's report leaves to the engine (`Meaning.open`)."""
    meaning = report_of(sql).meaning
    return frozenset(meaning.open or ()) if meaning else frozenset()


def sum_columns(sql: str) -> dict[int, str]:
    """The output columns that are themselves a `SUM` or an `AVG` of doubles in the
    query, by index. A value computed from one, picked by one or beside one is
    not, nor is a sum of integers, which is exact."""
    doubles = {c for cols in TABLES.values() for c, ty in cols.items() if ty == DOUBLE}
    items = [e.unalias() for e in sqlglot.parse_one(sql, dialect="duckdb").expressions]
    return {
        i: e.sql_name()
        for i, e in enumerate(items)
        if isinstance(e, exp.Sum | exp.Avg) and e.this.name in doubles
    }


def _finite_doubles(tables: Mapping[str, list[tuple]]) -> list[float]:
    doubles = (v for rows in tables.values() for r in rows for v in r if isinstance(v, float))
    return [abs(v) for v in doubles if math.isfinite(v)]


def sum_slack(sql: str, tables: Mapping[str, list[tuple]]) -> float:
    """How far a sum of the input's doubles may be from the exact one, where the
    report leaves the order of addition open (`sum_order`): n terms added in any
    order are off by at most n · 2⁻⁵³ · Σ|x|, which is more than the sum itself
    where huge terms cancel. 0.0 where the order is not open."""
    if "sum_order" not in open_choices(sql):
        return 0.0
    terms = _finite_doubles(tables)
    return len(terms) * sum(x * 2.0**-53 for x in terms)


def average_slack(con: Connection, sql: str) -> dict[int, float]:
    """How far the output columns that are an `AVG` of integers may be from the exact
    mean where it is added as doubles, as the portable semantics does: not at all while
    `n · max |x| ≤ 2⁵³` (D35, amended for #1608), else by the rounding of n terms and of
    each term's cast. DuckDB counts the terms and finds the largest over the query's own
    `FROM` and `WHERE`: a step may compute larger integers than the tables hold."""
    query = sqlglot.parse_one(sql, dialect="duckdb")
    slack = {}
    for i, e in enumerate(e.unalias() for e in query.expressions):
        if not isinstance(e, exp.Avg):
            continue
        x = e.this.sql("duckdb")
        top = f"MAX(ABS(TRY_CAST({x} AS HUGEINT)))"
        terms = exp.select(
            f"COUNT({x}) AS n",
            f"{top}::DOUBLE AS top",
            f"typeof(ANY_VALUE({x})) LIKE '%INT%' AND COUNT({x}) * {top} > 2::HUGEINT**53 AS wide",
            dialect="duckdb",
        )
        for part in ("from_", "from", "joins", "where"):
            if query.args.get(part):
                terms.set(part, query.args[part])
        [(n, top, wide)] = _arrow_rows(duckdb_sql(con, terms.sql("duckdb")))
        if wide:
            slack[i] = (n + 1) * top * 2.0**-53
    return slack


def may_overflow(value: object, sql: str, tables: Mapping[str, list[tuple]]) -> bool:
    """Whether `value` is an infinity or a NaN that a sum may give by leaving the
    double range part-way (duckdb-sum-partial-overflow): the report leaves that
    open, and the input's doubles are large enough for it."""
    if not isinstance(value, float) or math.isfinite(value):
        return False
    needed = {"sum_order", "float_overflow"} | ({"nan_creation"} if math.isnan(value) else set())
    return needed <= open_choices(sql) and math.isinf(sum(_finite_doubles(tables)))


def _arrow_rows(table: Any) -> list[tuple]:
    # Column-wise: a join may repeat a column name.
    return list(zip(*(c.to_pylist() for c in table.columns), strict=True))


def lean_plan(plan: str) -> str:
    """The plan as `substrait-check` prints it (`Rel.render`)."""
    out = run_checker((), plan)[1]
    return out.split("\ntables:")[0].split("\narity:")[0]


def _types(schema: pa.Schema) -> list[str]:
    """Column types, with Substrait's one string type and timestamps of any
    unit (an engine may give a timestamp literal nanoseconds, plans have
    microseconds); an all-NULL column of Arrow's `null` type matches any."""

    def name(t: pa.DataType) -> str:
        if pa.types.is_null(t):
            return "?"
        if pa.types.is_timestamp(t):
            return f"timestamp[{t.tz}]" if t.tz else "timestamp"
        return str(t)

    return [name(f.type) for f in plain_schema(schema)]


def _same_types(a: list[str], b: list[str]) -> bool:
    """`_types` agree, an all-NULL column's `?` matching any type."""
    return len(a) == len(b) and all(x == y or "?" in (x, y) for x, y in zip(a, b, strict=True))


class Session:
    """A connection holding the generated tables."""

    def __init__(self, tables: Mapping[str, list[tuple]]):
        self.tables = {name: list(tables.get(name, [])) for name in TABLES}
        self.con = connect("duckdb")
        for name, rows in self.tables.items():
            self.con.create(name, SCHEMAS[name], rows)

    def plan(self, sql: str) -> str:
        try:
            plan = json.dumps(self.lift(sql).plan)
        except Exception as e:  # noqa: BLE001 - the producer refusing is not a finding
            raise Refused(f"producer: {e}") from e
        code, out, err = run_checker((), plan)
        if code != 0 or "well-formed: yes" not in out:
            raise Refused(f"checker: {(err or out).strip()[-200:]}")
        return plan

    def lift(self, sql: str) -> Lifted:
        """The lift of `sql` over this session's tables as stored (`lifted`)."""
        schemas = tuple((n, ibis.Schema.from_pyarrow(self.con.schema(n))) for n in self.con._arrow)
        return lifted(sql, schemas)

    def lean(self, plan: str) -> list[tuple]:
        inlined = inline_tables(json.loads(plan), self.tables)
        return lean_values(json.dumps(inlined))

    def duckdb(self, sql: str) -> list[tuple]:
        return _arrow_rows(duckdb_sql(self.con, sql))

    def written_with_data(self, plan: str) -> str:
        """The plan as written for the engines, with the tables inlined."""
        return json.dumps(inline_tables(json.loads(written_plan(plan)), self.tables))


@functools.lru_cache(maxsize=256)
def lifted(sql: str, schemas: tuple[tuple[str, ibis.Schema], ...]) -> Lifted:
    """The lift of the query under `SEMANTICS` over tables of `schemas`, once
    per query and schemas: the plan a `Session` checks and the schema the lift
    declares for it."""
    return lift_sql_plan(sql, dict(schemas), SEMANTICS)


@functools.lru_cache(maxsize=256)
def report_of(sql: str) -> Report:
    """`verify`'s report on the query, once per query: the oracles below each
    read it. It states no postcondition, so there is no counterexample to
    search for."""
    return verify(sql, tables=SCHEMAS, semantics=SEMANTICS, counterexamples=0)


@functools.lru_cache(maxsize=256)
def portable_report(sql: str) -> Report | None:
    """`report_of` under the default, portable semantics, None where that refuses the query."""
    try:
        return verify(sql, tables=SCHEMAS, counterexamples=0)
    except UnsupportedError:
        return None


def listed_issues(sql: str) -> list[str]:
    """What the report lists for the query: its errors and its assumptions."""
    report = report_of(sql)
    return [str(i) for i in report.issues + report.assumed]


#: The kinds of `Issue` a DuckDB error stands for, by a phrase of its message.
DUCKDB_RAISES: tuple[tuple[str, frozenset[str]], ...] = (
    ("division by zero", frozenset({"division by zero"})),
    (
        "overflow",
        frozenset({"overflow", "SUM overflow", "overflow to infinity", "cast out of range"}),
    ),
    ("out of range", frozenset({"overflow", "SUM overflow", "cast out of range"})),
)


def duckdb_kinds(error: BaseException) -> frozenset[str]:
    """The kinds of `Issue` DuckDB's `error` may stand for; empty for one no
    issue explains (a malformed query, an internal error)."""
    text = str(error).lower()
    return frozenset().union(*(kinds for phrase, kinds in DUCKDB_RAISES if phrase in text))


#: The kinds of `Issue` Spark's own errors stand for, by their error class
#: (spark-int-arith, spark-sum-int, spark-int-divide, spark-int-modulus,
#: spark-cast-int-narrow, spark-cast-double-to-int). A class that isn't here
#: explains no raise.
SPARK_RAISES: dict[str, frozenset[str]] = {
    "ARITHMETIC_OVERFLOW": frozenset({"overflow", "SUM overflow"}),
    "BINARY_ARITHMETIC_OVERFLOW": frozenset({"overflow"}),
    "CAST_OVERFLOW": frozenset({"overflow", "cast out of range"}),
    "DIVIDE_BY_ZERO": frozenset({"division by zero"}),
    "REMAINDER_BY_ZERO": frozenset({"division by zero"}),
}


def engine_kinds(error: BaseException) -> frozenset[str]:
    """The kinds of `Issue` an engine's own error on a written plan stands for,
    read from its error class (Spark's `getCondition`); empty for any other."""
    condition = getattr(error, "getCondition", None)
    name = condition() if callable(condition) else None
    return SPARK_RAISES.get(str(name).split(".", 1)[0], frozenset())


def lean_found(plan_with_data: str) -> Iterator[str]:
    """The issues the checker finds on the data, by `--may-raise`, `--assumed` and
    `--raises`, each asked only when the one before didn't settle it."""
    for ask in (lean_may_raise, lean_assumed, lean_raises):
        if found := ask(plan_with_data):
            yield found.rsplit(".", 1)[-1]


def lean_finds(plan_with_data: str, kinds: frozenset[str]) -> bool:
    """Whether the checker finds an issue of one of `kinds` on the data."""
    names = lean_found(plan_with_data)
    return any(n in kinds or (n in ISSUE_CONSTRUCTORS and issue_name(n) in kinds) for n in names)


def lean_kind(error: LeanRaised) -> frozenset[str]:
    """The kind of `Issue` the reference raised (`--raises` names its
    constructor)."""
    return frozenset({issue_name(str(error).strip().rsplit(".", 1)[-1])})


def breaks_assumption(s: Session, plan: str, sql: str) -> bool:
    """Whether the data breaks an assumption the report lists, as Lean finds
    it (`lean_assumed`): DuckDB's SQL runs without the written plan's check
    of it, so its value or its raise there is its own (#2162). Where the
    writer refuses the plan (#2508), Lean reads it as lifted."""
    try:
        data = s.written_with_data(plan)
    except UnsupportedError:
        data = json.dumps(inline_tables(json.loads(plan), s.tables))
    kind = lean_assumed(data)
    return kind is not None and any(i.split(":", 1)[0] == kind for i in listed_issues(sql))


def breaks_its_kind(message: str, listed: list[str], plan_with_data: str) -> bool:
    """Whether an engine's tagged raise is of a kind the report lists and the
    checker finds on the data, by `--may-raise`, `--assumed` or `--raises`: a
    proof claims nothing of a run on data that breaks what it assumes. The
    fuzz's rule where the report lists several issues of the kind, or the first
    one the checker names is of another kind (ruling 236, amendment B);
    `checked`, the replay's, needs exactly one listed (C1)."""
    kinds, lean = _kinds(message.split("sverify:", 1)[1].strip())
    return bool(_named(kinds, listed)) and any(n in lean for n in lean_found(plan_with_data))


#: The raises the fuzz's own rules excused, each as its group, engine and SQL, for
#: the nightly's summary (ruling 236, amendments B, C and E):
#: - `tagged`: a written check's (`breaks_its_kind`), which `checked` would not excuse;
#: - `on the data`: an engine's own error of a kind the report predicts and the
#:   checker finds on the data;
#: - `guard`: a guard's in Lean, which a broken precondition rules out.
EXCUSED: list[tuple[str, str, str]] = []
#: The engine's own errors of a kind the report predicts and the checker does not find
#: on the data, each with its engine, message and case (`case_json`): a raise at a place the
#: plan does not have (#5151) could hide here, and only the data tells it from another.
REPORT_ONLY: list[dict[str, Any]] = []
#: The comparisons of sums of doubles that held only by a rule of `rows_agree`, with
#: the cells it let pass, Lean's and the engine's, and the case.
HELD: list[dict[str, Any]] = []
#: The query of each comparison those rules could apply to (`adds_doubles`).
ADDED: list[str] = []
#: Where `main` writes them, beside `--json`'s file.
EXCUSED_FILE = "excused.json"


def excused_record() -> dict[str, Any]:
    """`EXCUSED` as the batch's record keeps it, a number for each group; `REPORT_ONLY`
    and `HELD`, whose cases `--replay` runs again; and how many `ADDED`."""
    return {
        **{g: sum(e[0] == g for e in EXCUSED) for g in ("tagged", "on the data", "guard")},
        "report only": REPORT_ONLY,
        "held": HELD,
        "added": len(ADDED),
    }


def adds_doubles(sql: str, rows: Sequence[tuple]) -> bool:
    """Whether the rows hold doubles and the query adds some in an order its
    report leaves open. The SQL is read first, which spares most queries a
    `verify`."""
    return (
        re.search(r"\b(SUM|AVG)\(", sql) is not None
        and any(isinstance(v, float) for r in rows for v in r)
        and "sum_order" in open_choices(sql)
    )


def rows_agree(
    engine: str,
    query: Query,
    tables: Mapping[str, list[tuple]],
    lean: Sequence[tuple],
    got: Sequence[tuple],
    own_sql: bool = False,
    means: Mapping[int, float] | None = None,
) -> bool:
    """Whether an engine's rows are Lean's, the `sum_columns` up to the order it adds
    doubles in (`sum_slack`; ruling 236, amendments D and G). For the engine's
    `own_sql`, which has no written check, they may also overflow part-way
    (`may_overflow`; amendment F). A portable run may round the `means` of large
    integers (`average_slack`)."""
    if adds_doubles(query.sql, lean):
        ADDED.append(query.sql)
    cells = _cells(lean, got, query.ordered)
    if cells is None:
        return False
    apart = [(i, a, b) for i, a, b in cells if not _same(a, b, (means or {}).get(i, 0.0))]
    if not apart:
        return True
    sums = sum_columns(query.sql)
    if any(i not in sums for i, _, _ in apart):
        return False
    beyond = [
        c
        for c in apart
        if own_sql and isinstance(c[1], float) and may_overflow(c[2], query.sql, tables)
    ]
    order = [c for c in apart if c not in beyond]
    slack = sum_slack(query.sql, tables) if order else 0.0
    if not all(_same(a, b, slack) for _, a, b in order):
        return False
    # A bound that is no smaller than the values told nothing apart.
    blind = any(_same(a, 0.0, slack) and _same(b, 0.0, slack) for _, a, b in order)
    case = case_json((query, tables))
    for rule, held in (("order", order), ("overflow", beyond)):
        if held:
            HELD.append(
                {
                    **case,
                    "rule": rule,
                    "engine": engine,
                    "blind": rule == "order" and blind,
                    "columns": sorted({sums[i] for i, _, _ in held}),
                    "cells": [[_encode(a), _encode(b)] for _, a, b in held],
                }
            )
    return True


def breaks_need(
    s: Session, report: Report, kinds: frozenset[str] | None = None, table: str | None = None
) -> bool:
    """Whether the input breaks a precondition the report infers: against an issue of
    one of `kinds`, or one that names no issue; on `table`, where given."""
    return any(
        duckdb_sql(s.con, f"SELECT 1 FROM {n.table} WHERE ({n.sql}) IS FALSE LIMIT 1").num_rows
        for n in report.needs
        if (kinds is None or n.issue is None or n.issue.kind in kinds) and table in (None, n.table)
    )


def report_explains(s: Session, report: Report, error: Exception) -> bool:
    """Whether the `report` says that its run may raise `error`: a check of a kind it
    lists, or a precondition it infers or assumes, which the rows of the table break."""
    if isinstance(error, PreconditionError):
        named = error.source is not None
        return breaks_need(s, report, table=error.source) if named else bool(report.assumed)
    listed = [str(i) for i in report.issues + report.assumed]
    message = tagged(error)
    if message is None:
        return False
    text = message.split("sverify:", 1)[1].strip()
    # A check says a tag (`TAGS`), or the kind itself: "domain error: -inf".
    kinds = (*_kinds(text)[0], text.split(":", 1)[0], named_issue(error) or "")
    return bool(_named(kinds, listed))


def reports_runtime_error(s: Session, sql: str, kinds: frozenset[str]) -> bool:
    """Whether `verify` reports a runtime error of one of `kinds` on this
    input: it names one, or the input breaks a precondition that rules one
    out (`x IS NULL OR x <> 0`), which the proof rests on (#638, #2101). An
    issue of another kind does not explain the raise."""
    listed = any(i.kind in kinds for i in report_of(sql).errors)
    return listed or breaks_need(s, report_of(sql), kinds)


def guard_ruled_out(s: Session, sql: str, kinds: frozenset[str]) -> bool:
    """Whether Lean's raise is a guard's, which a precondition the input breaks
    rules out: the bound that keeps `k` off -2⁶³ for `k // k` also keeps the
    guard of `k % -1` from raising (ruling 236, amendment E)."""
    ruled_out = frozenset({"overflow", "division by zero"})
    return "raised by a guard" in kinds and breaks_need(s, report_of(sql), ruled_out)


def check(
    query: Query,
    tables: Mapping[str, list[tuple]],
    oracles: Sequence[str] = ("rows", "engines", "portable", "runtime", "tlp"),
    refusals: bool = False,
    engines: Sequence[str] = ENGINES,
) -> list[Finding]:
    """Disagreements between Lean and the `engines` on one query and input.
    An engine refusing the written plan (`UnsupportedError`) is skipped, or with
    `refusals` a finding: a hand-written regression must run on the engines.

    Raises `Refused` when the query is outside the model."""
    s = Session(tables)
    plan = s.plan(query.sql)
    findings: list[Finding] = []

    def found(oracle: str, detail: str, **extra: Any) -> None:
        extra["Lean's plan"] = lean_plan(plan)
        findings.append(Finding(oracle, query.sql, s.tables, detail, extra))

    try:
        lean = s.lean(plan)
    except LeanRaised as e:
        # The reference raises (a zero divisor, an overflow): `verify` must
        # report the possible runtime error, as for an engine that raises.
        kinds = lean_kind(e)
        if reports_runtime_error(s, query.sql, kinds):
            return findings
        if guard_ruled_out(s, query.sql, kinds):
            EXCUSED.append(("guard", "Lean", query.sql))
        else:
            found("runtime", f"Lean raises {e}; verify reports no runtime error of its kind")
        return findings
    try:
        df_table = duckdb_sql(s.con, query.sql)
        df, df_error = _arrow_rows(df_table), None
    except Exception as e:  # noqa: BLE001 - recorded below
        df_table, df, df_error = None, None, e

    if (
        "runtime" in oracles
        and df_error is not None
        and not reports_runtime_error(s, query.sql, duckdb_kinds(df_error))
        and not breaks_assumption(s, plan, query.sql)
    ):
        found("runtime", f"DuckDB raises {df_error!r}; verify reports no runtime error of its kind")
    if (
        "rows" in oracles
        and df is not None
        and not rows_agree("DuckDB's SQL", query, s.tables, lean, df, own_sql=True)
        and not breaks_assumption(s, plan, query.sql)
    ):
        found("rows", f"Lean:   {lean!r}\nDuckDB: {df!r}")
    if "rows" in oracles and df_table is not None:
        # The lift reads the SQL as DuckDB types it (U-2026-11-02).
        declared = _types(s.lift(query.sql).schema.to_pyarrow())
        if not _same_types(native := _types(df_table.schema), declared):
            found("types:lift", f"DuckDB's SQL: {native}\nthe lift: {declared}")
    written = None
    if "engines" in oracles and df_error is None:
        # The writer may refuse a step the model does not cover yet, naming
        # its issue: outside the model, as for the producer.
        with contextlib.suppress(UnsupportedError):
            written = written_plan(plan)
    if written is not None:
        for engine in engines:
            try:
                # As `Report.run` runs it: a result whose order no ORDER BY
                # fixes is a bag, which the engine may build in any order
                # (`rows="multiset"`, #3072), and `±∞` is a value but under
                # the portable semantics (#747).
                rows = None if query.ordered else "multiset"
                finite = _finite(SEMANTICS == "portable")
                out = _run_plan(s.con, written, engine, finite=finite, rows=rows)
            except UnsupportedError as e:  # refused on purpose: not a finding
                if refusals:
                    found(f"rows:{engine}", f"{engine} refuses the written plan: {e}")
                continue
            except Exception as e:  # noqa: BLE001 - recorded
                # The written plan's own check of a reported assumption: the
                # report lists it and Lean finds it on this data (#2162).
                if message := tagged(e):
                    listed, data = listed_issues(query.sql), s.written_with_data(plan)
                    if checked(message, listed, data):
                        continue
                    if breaks_its_kind(message, listed, data):
                        EXCUSED.append(("tagged", engine, query.sql))
                        continue
                elif (kinds := engine_kinds(e)) and reports_runtime_error(s, query.sql, kinds):
                    # The engine's own error, which `verify` reports, or which the
                    # run's check of an inferred precondition stops first.
                    if lean_finds(s.written_with_data(plan), kinds):
                        EXCUSED.append(("on the data", engine, query.sql))
                    else:
                        case = case_json((query, s.tables))
                        REPORT_ONLY.append({"engine": engine, "error": str(e)[:300], **case})
                    continue
                found(f"rows:{engine}", f"{engine} raises {said(e)} (Lean: {lean!r})")
                continue
            got = _arrow_rows(out)
            if not rows_agree(engine, query, s.tables, lean, got):
                found(f"rows:{engine}", f"Lean: {lean!r}\n{engine}: {got!r}")
                continue
            # The types `Report.output` declares, which `Report.run` returns
            # on every engine: the reference's, not the dialect's (ruling 452).
            report = report_of(query.sql)
            declared = _types(ibis.schema(report.output).to_pyarrow())
            types = _types(report._declared_widths(out).schema)
            if not _same_types(types, declared):
                found(f"types:{engine}", f"Report.output: {declared}\n{engine}: {types}")
    if "portable" in oracles and df_error is None and (report := portable_report(query.sql)):
        means = average_slack(s.con, query.sql)
        for engine in engines:
            try:
                with warnings.catch_warnings(action="ignore", category=UnverifiedRunWarning):
                    got = _arrow_rows(report.run(s.con, engine, unverified=True))
            except (UnsupportedError, RouteError):
                continue
            except Exception as e:  # noqa: BLE001 - recorded
                # The portable semantics raises where the engines differ, and its report says so.
                if not report_explains(s, report, e):
                    found(f"portable:{engine}", f"{engine} raises {said(e)} (Lean: {lean!r})")
                continue
            if not rows_agree(engine, query, s.tables, lean, got, means=means):
                found(f"portable:{engine}", f"Lean: {lean!r}\n{engine}: {got!r}")
    if "tlp" in oracles and query.base and query.tlp_pred:
        p = query.tlp_pred
        parts = [
            f"{query.base} WHERE {p}",
            f"{query.base} WHERE NOT ({p})",
            f"{query.base} WHERE ({p}) IS NULL",
        ]
        try:
            whole = s.lean(s.plan(query.base))
            split = [r for part in parts for r in s.lean(s.plan(part))]
        except (Refused, LeanRaised):
            # A predicate that raises (a zero divisor) partitions nothing;
            # the runtime oracle covers the raise itself.
            pass
        else:
            if not same_rows(whole, split):
                found("tlp", f"whole: {whole!r}\nTRUE+FALSE+NULL parts: {split!r}", predicate=p)
    return findings


def check_contract(
    query: Query, tables: Mapping[str, list[tuple]], pre: str | None, post: str
) -> list[Finding]:
    """If `verify` proves `post` from `pre` (on `t`), it holds on DuckDB's
    output for `tables`, whose `t` must meet `pre`."""
    s = Session(tables)
    s.plan(query.sql)
    requires = {"t": [pre]} if pre else {}
    try:
        report = verify(
            query.sql, requires=requires, ensures=[post], tables=SCHEMAS, semantics=SEMANTICS
        )
    except Exception as e:  # noqa: BLE001 - e.g. the producer refusing the condition query
        raise Refused(f"verify: {e}") from e
    if not report.ensures[0].proved:
        return []
    check_sql = f"SELECT * FROM ({query.sql}) AS r WHERE NOT COALESCE(({post}), FALSE)"
    try:
        bad = s.duckdb(check_sql)
    except Exception:  # noqa: BLE001 - a runtime error is the `runtime` oracle's business
        return []
    if not bad:
        return []
    return [
        Finding(
            "ensures",
            query.sql,
            s.tables,
            f"proved {post!r} from {pre!r}, but DuckDB gives violating rows {bad!r}",
            {"requires": pre, "ensures": post},
        )
    ]


# --- search ----------------------------------------------------------------------

cases = st.tuples(queries(), tables())


@st.composite
def contract_cases(draw: st.DrawFn) -> tuple[Query, dict[str, list[tuple]], str | None, str]:
    q = draw(queries())
    pre = draw(st.one_of(st.none(), st.sampled_from(sorted(PRECONDITIONS))))
    data = draw(tables())
    if pre:
        data["t"] = [r for r in data["t"] if PRECONDITIONS[pre](r)]
    return q, data, pre, draw(postconditions(q.out))


def note(case: tuple) -> None:
    """Write the case about to be checked to `$SVERIFY_FUZZ_PROGRESS`, if set,
    so a batch the nightly run's watchdog stops (`sverify_dev.fuzz_nightly`)
    still names the case it was on. Written whole, then renamed into place."""
    if path := os.environ.get("SVERIFY_FUZZ_PROGRESS"):
        tmp = f"{path}.tmp"
        Path(tmp).write_text(json.dumps(case_json(case)), encoding="utf-8")
        os.replace(tmp, path)


def checker_memory(case: tuple, e: CheckerMemoryError) -> Finding:
    """The checker went over its memory cap on a case (#1074): a finding of
    its own, with the plan the producer writes for the query."""
    query, tables = case[0], case[1]
    try:
        plan: str = json.dumps(Session(tables).lift(query.sql).plan)
    except Exception as err:  # noqa: BLE001 - the plan is extra detail
        plan = f"(not produced: {err!r})"
    return Finding("checker", query.sql, dict(tables), f"memory cap: {e}", {"plan": plan}, case)


class Counts(TypedDict):
    """What a suite did, for the nightly (`fuzz_nightly.broken`)."""

    cases: int
    compared: int
    """Those compared with an oracle."""
    broken: int
    """Those the suite itself failed on."""
    without_rows: NotRequired[list[str]]
    """The classes of case of which none was compared, for a suite that has classes."""
    covers: NotRequired[str]
    """Which types and engines the suite draws, and which it doesn't."""


#: What `_findings` did.
COUNTS: Counts = {"cases": 0, "compared": 0, "broken": 0}


def _findings(case: tuple, engines: Sequence[str] = ENGINES) -> list[Finding]:
    """The findings on a case, the written plans run on `engines`."""
    note(case)
    COUNTS["cases"] += 1
    try:
        found = check_contract(*case) if len(case) == 4 else check(*case, engines=engines)
        COUNTS["compared"] += 1
    except Refused:
        return []
    except CheckerMemoryError as e:
        return [checker_memory(case, e)]
    except Exception as e:  # noqa: BLE001 - a harness error is a finding; it must not end the run
        COUNTS["broken"] += 1
        query, tables = case[0], case[1]
        return [Finding("harness", query.sql, dict(tables), f"{type(e).__name__}: {e}", {}, case)]
    return found


def search(
    budget: float, seed: int = 0, contracts: bool = True, engines: Sequence[str] = ENGINES
) -> list[Finding]:
    """Distinct, shrunk findings within `budget` seconds, the written plans
    run on `engines`."""
    rng = random.Random(seed)
    deadline = time.monotonic() + budget
    found: dict[tuple[str, str], Finding] = {}
    while time.monotonic() < deadline:
        strategy = contract_cases() if contracts and rng.random() < 0.3 else cases
        cfg = settings(
            max_examples=200,
            database=None,
            deadline=None,
            suppress_health_check=list(HealthCheck),
        )

        # The first findings of this search, before Hypothesis shrinks them.
        first: list[tuple[tuple, Finding]] = []

        def new(case: tuple, first: list[tuple[tuple, Finding]] = first) -> bool:
            # A checker over its memory cap is kept as found, unshrunk:
            # shrinking would run the runaway again and again.
            fs = _findings(case, engines)
            for f in fs:
                if f.oracle == "checker" and f.signature() not in found:
                    found[f.signature()] = f
                    print(f, end="\n\n", flush=True)
            fresh = [f for f in fs if f.oracle != "checker" and f.signature() not in found]
            if fresh and not first:
                first.extend((case, f) for f in fresh)
            return bool(fresh)

        try:
            case = find(
                strategy,
                new,
                settings=cfg,
                random=random.Random(rng.random()),
            )
        except NoSuchExample:
            continue
        except Flaky:
            # A finding that a second run of its case does not give, such as an
            # engine's transient error: kept as it first came, and the search
            # goes on (#747).
            for once, f in first:
                again = replace(f, oracle=f"flaky:{f.oracle}", case=once)
                if again.signature() not in found:
                    found[again.signature()] = again
                    print(again, end="\n\n", flush=True)
            continue
        for f in _findings(case, engines):
            f.case = case
            found.setdefault(f.signature(), f)
            print(f, end="\n\n", flush=True)
    return list(found.values())


# --- records and replay ------------------------------------------------------------


def _encode(v: object) -> object:
    """A table value as JSON: timestamps, dates, decimals and non-finite doubles
    tagged."""
    if isinstance(v, dt.datetime):
        return {"ts": v.isoformat()}
    if isinstance(v, dt.date):
        return {"date": v.isoformat()}
    if isinstance(v, float) and not math.isfinite(v):
        return {"float": repr(v)}
    if isinstance(v, Decimal):
        return {"decimal": str(v)}
    return v


def _decode(v: object) -> object:
    if isinstance(v, dict):
        if "ts" in v:
            return dt.datetime.fromisoformat(v["ts"])
        if "date" in v:
            return dt.date.fromisoformat(v["date"])
        if "decimal" in v:
            return Decimal(v["decimal"])
        return float(v["float"])
    return v


def case_json(case: tuple) -> dict[str, Any]:
    """A case (a `cases` or `contract_cases` draw) as JSON; `case_of` reads it."""
    query, tables, *contract = case
    record: dict[str, Any] = {
        "sql": query.sql,
        "query": {
            "sql": query.sql,
            "out": query.out,
            "ordered": query.ordered,
            "base": query.base,
            "tlp_pred": query.tlp_pred,
        },
        "tables": {k: [[_encode(v) for v in r] for r in rows] for k, rows in tables.items()},
    }
    if contract:
        record["requires"], record["ensures"] = contract
    return record


def case_of(record: Mapping[str, Any]) -> tuple:
    """The case a `case_json` record holds."""
    q = record["query"]
    query = Query(q["sql"], q["out"], q["ordered"], q["base"], q["tlp_pred"])
    tables = {
        k: [tuple(_decode(v) for v in r) for r in rows] for k, rows in record["tables"].items()
    }
    if "ensures" in record:
        return (query, tables, record["requires"], record["ensures"])
    return (query, tables)


def to_json(f: Finding, seed: int, engines: Sequence[str] = ENGINES) -> dict[str, Any]:
    """A finding with the case it was found on, and the engines it was found
    on, which `replay` checks again."""
    record: dict[str, Any] = {
        "oracle": f.oracle,
        "sql": f.sql,
        "detail": f.detail,
        "extra": {k: str(v) for k, v in f.extra.items()},
        "seed": seed,
        "engines": list(engines),
    }
    if f.case is not None:
        record.update(case_json(f.case))
    return record


def replay(record: Mapping[str, Any], engines: Sequence[str] | None = None) -> list[Finding]:
    """The findings on a recorded case (`to_json`, `case_json`) today: the same
    oracle again means the disagreement reproduces. On `engines`, or those the
    finding was recorded with."""
    own = [record["engine"]] if "engine" in record else record.get("engines")
    return _findings(case_of(record), tuple(engines or own or ENGINES))


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--budget", type=float, default=60.0, help="seconds (default 60)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--json", type=Path, help="also write the findings, with their cases, here")
    parser.add_argument("--counts", type=Path, help="also write `COUNTS` here")
    parser.add_argument(
        "--replay",
        type=Path,
        help="check a recorded finding (`--json`), or a raise that `excused.json` keeps, again, on "
        "its engines or those of --engine; "
        "1 if it reproduces",
    )
    parser.add_argument(
        "--engine",
        action="append",
        help="run the written plans on this engine (repeatable; default: the local ones, "
        "`spark` needs a JVM)",
    )
    args = parser.parse_args(argv)
    if args.replay:
        record = json.loads(args.replay.read_text())
        again = [
            f for f in replay(record, args.engine) if f.oracle == record.get("oracle", f.oracle)
        ]
        for f in again:
            print(f, end="\n\n")
        for e in REPORT_ONLY:
            print(f"{e['engine']} raises, excused since the report predicts it: {e['error']}\n")
        print("reproduces" if again else "does not reproduce")
        raise SystemExit(1 if again else 0)
    engines = tuple(args.engine or ENGINES)
    findings = search(args.budget, args.seed, engines=engines)
    if args.counts:
        args.counts.write_text(json.dumps(COUNTS))
    if args.json:
        args.json.write_text(
            json.dumps([to_json(f, args.seed, engines) for f in findings], indent=1)
        )
        args.json.with_name(EXCUSED_FILE).write_text(json.dumps(excused_record(), indent=1))
    print(f"{len(findings)} distinct finding(s)")


if __name__ == "__main__":
    main()
