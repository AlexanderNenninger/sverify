"""Decisions on rounded doubles: a random search for proved plans whose rows
hang on the last digit of a double `SUM` or `AVG` (#5211, ruling 492).

An engine adds doubles in an order of its own, so its sum can miss the exact
one by a digit, or by its whole value where terms cancel. A plan that decides
on such a sum (a filter, a rank, a `LIMIT`, the end of a function's domain)
must give the reference's rows or refuse. The data puts the exact sums right
at the decision, where a wrong digit shows.

Three classes, each with an equal share of the time:

- `ties`: SQL, a decision as an aggregate, a window or a relation over the
  sums, by `Report.run` over the rows in a random order;
- `edges`: an expression at the end of its domain, at a change of sign or at
  the largest double, whose postcondition a run that gives rows must keep;
- `steps`: a node of one to three steps over a Delta table, built at once or
  refreshed after an append, into a sink or none.

The reference is the plan's last part over the exact sums, rounded once, run
by plain DuckDB, which then has nothing left to add.

A class that never gives a row checks nothing. That is a finding of its own
(`empty`), so a change that makes every plan refuse shows in the report.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import tempfile
import time
import warnings
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING, Any

import deltalake
import duckdb
import ibis
import ibis.expr.types as ir
import pyarrow as pa
from ibis import _

import sverify as sv
from sverify import io
from sverify.engine import ENGINES

if TYPE_CHECKING:
    from sverify_dev.fuzz import Counts

SOURCE = {"id": "!int64", "x": "!float64"}
ROWS = pa.schema([pa.field("id", pa.int64(), False), pa.field("x", pa.float64(), False)])
#: The exact sums, one row for each id: what every reference reads.
SUMS = {"id": "int64", "s": "float64", "a": "float64", "n": "int64"}

#: How a run refuses, by exception.
REFUSALS = (
    "PreconditionError",
    "RouteError",
    "Unsupported",
    "UnsupportedError",
    "UnverifiedRunError",
    "VerificationError",
)

Case = dict[str, Any]
Groups = Sequence[Sequence[float]]


# --- the reference ------------------------------------------------------------------


def exact_sums(groups: Groups) -> list[tuple[int, float, float, int]]:
    """Each group's id, exact `SUM` and `AVG` rounded once, and `COUNT`."""
    out = []
    for i, xs in enumerate(groups):
        total = sum(map(Fraction, xs), Fraction(0))
        out.append((i, float(total), float(total / len(xs)), len(xs)))
    return out


def reference(sql: str, sums: Sequence[tuple]) -> list[dict[str, Any]]:
    """`sql` over the table `sums` by plain DuckDB."""
    with duckdb.connect() as con:
        con.execute("CREATE TABLE sums (id BIGINT, s DOUBLE, a DOUBLE, n BIGINT)")
        con.executemany("INSERT INTO sums VALUES (?, ?, ?, ?)", sums)
        return con.sql(sql).to_arrow_table().to_pylist()


def bag(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """The rows as text, in no order. The decisions output integers, strings,
    booleans and lists of integers, never a double."""
    return sorted(str([r[k] for k in sorted(r)]) for r in rows)


def table(groups: Groups, order: int) -> pa.Table:
    """The groups' rows, shuffled with the seed `order`."""
    rows = [(i, x) for i, xs in enumerate(groups) for x in xs]
    random.Random(order).shuffle(rows)
    ids, xs = zip(*rows, strict=True)
    return pa.table({"id": ids, "x": xs}, schema=ROWS)


def rows_of(report: sv.Report, tab: pa.Table, engine: str) -> list[dict[str, Any]]:
    con = sv.connect(engine)
    con.put("t", tab)
    return report.run(con, engine).to_pylist()


# --- ties ---------------------------------------------------------------------------

B = 1e16
#: Groups whose exact sums, or whose rounded ones, meet; the first is at the literal,
#: but for `apart`, where a guarded comparison has the room to give rows.
TIES: dict[str, Groups] = {
    "tenths": [[0.1, 0.2, 0.3], [0.6], [0.3, 0.3]],
    "third": [[0.1, 0.2], [0.3], [0.2, 0.1]],
    "ten tenths": [[0.1] * 10, [1.0], [0.5, 0.5]],
    "big": [[B, 1.0, 1.0], [B + 2], [1.0, B, 1.0]],
    "cancel": [[B, 1.0, -B], [1.0], [1.0, B, -B]],
    "reordered": [[0.1, 0.7, 0.2, 0.3], [0.3, 0.2, 0.7, 0.1], [1.3]],
    "apart": [[0.25, 0.5], [5.0, 0.25], [2.0, 0.5]],
}
#: The sums in SQL, and the column of `sums` that is their reference.
INNER = {
    "sum": ("SELECT id, SUM(x) AS s FROM t GROUP BY id", "s"),
    "avg": ("SELECT id, AVG(x) AS s FROM t GROUP BY id", "a"),
    "window sum": (
        "SELECT DISTINCT id, s FROM (SELECT id, SUM(x) OVER (PARTITION BY id) AS s FROM t)",
        "s",
    ),
    "max of sum": (
        "SELECT id, MAX(s) AS s FROM (SELECT id, SUM(x) AS s FROM t GROUP BY id) GROUP BY id",
        "s",
    ),
    "sum of case": (
        "SELECT id, SUM(CASE WHEN x > -1e17::DOUBLE THEN x ELSE 0.0::DOUBLE END) AS s "
        "FROM t GROUP BY id",
        "s",
    ),
}
VALUES = ("s", "(- s)", "(s * 2.0::DOUBLE)", "(s + 1.0::DOUBLE)", "COALESCE(s, 0.0::DOUBLE)")
#: Over `z(id, v)`, `{lit}` being the first group's `v`: one row in all,
AGGREGATES = (
    "COUNT(DISTINCT v)",
    "first(id ORDER BY v, id)",
    "last(id ORDER BY v, id)",
    "list(id ORDER BY v, id)",
    "string_agg(CAST(id AS VARCHAR), ',' ORDER BY v, id)",
    "COUNT(*) FILTER (WHERE v > {lit})",
    "COUNT(CASE WHEN v > {lit} THEN 1 END)",
    "SUM(CASE WHEN v = {lit} THEN 1 ELSE 0 END)",
    "bool_or(v > {lit})",
    "SUM(CAST(floor(v) AS BIGINT))",
    "COUNT(DISTINCT CASE WHEN id < 50 THEN v END)",
    "first(id ORDER BY v, id) FILTER (WHERE id < 50)",
    "(MAX(v) > {lit})",
    "(MAX(v) = MIN(v))",
)
#: one row for each id,
COLUMNS = (
    "ROW_NUMBER() OVER (ORDER BY v, id)",
    "RANK() OVER (ORDER BY v)",
    "DENSE_RANK() OVER (ORDER BY v)",
    "NTILE(2) OVER (ORDER BY v, id)",
    "LAG(id) OVER (ORDER BY v, id)",
    "FIRST_VALUE(id) OVER (ORDER BY v, id)",
    "SUM(id) OVER (ORDER BY v, id ROWS UNBOUNDED PRECEDING)",
    "COUNT(*) OVER (PARTITION BY v)",
    "CASE WHEN v > {lit} THEN 1 ELSE 0 END",
    "(v <= {lit})",
    "(v IN ({lit}, 7.0::DOUBLE))",
    "CAST(floor(v) AS BIGINT)",
    "CAST(ceil(v) AS BIGINT)",
    "CAST(round(v) AS BIGINT)",
    "CAST(sign(v - {lit}) AS BIGINT)",
    "(NULLIF(v, {lit}) IS NULL)",
    "(greatest(v, {lit}) = {lit})",
)
#: or a query of its own.
RELATIONS = (
    "SELECT id FROM z WHERE v > {lit}",
    "SELECT id FROM z WHERE v = {lit}",
    "SELECT id FROM z ORDER BY v, id LIMIT 1",
    "SELECT id FROM z ORDER BY v DESC, id DESC LIMIT 1",
    "SELECT COUNT(*) AS n FROM (SELECT DISTINCT v FROM z)",
    "SELECT MIN(id) AS a, COUNT(*) AS n FROM z GROUP BY v",
    "SELECT a.id AS i, b.id AS j FROM z a JOIN z b ON a.v = b.v",
    "SELECT a.id AS i, b.id AS j FROM z a JOIN z b ON a.v < b.v",
    "SELECT a.id AS i, b.id AS j FROM z a LEFT JOIN z b ON a.v = b.v AND a.id < b.id",
    "SELECT id FROM z WHERE v IN (SELECT v FROM z WHERE id = 1)",
    "SELECT id FROM z WHERE v NOT IN (SELECT v FROM z WHERE id = 1)",
    "SELECT id FROM z WHERE v >= (SELECT MAX(v) FROM z)",
    "SELECT COUNT(*) AS n FROM (SELECT v FROM z WHERE id = 0 UNION SELECT v FROM z WHERE id = 1)",
    "SELECT COUNT(*) AS n FROM "
    "(SELECT v FROM z WHERE id = 0 INTERSECT SELECT v FROM z WHERE id = 1)",
)
DECISIONS = (
    *(f"SELECT {e} AS r FROM z" for e in AGGREGATES),
    *(f"SELECT id, {e} AS r FROM z" for e in COLUMNS),
    *RELATIONS,
)
BOUNDS = [_.x.between(-1e17, 1e17), _.id.between(0, 100), sv.max_rows(1000)]


def literal(case: Case, values: str, sums: Sequence[tuple]) -> float:
    """The literal the case compares with: the first group's `v` in the query `values`."""
    v = next(r["v"] for r in reference(values, sums) if r["id"] == 0)
    return v * 1.5 if case["data"] == "apart" else v


def draw_groups(rng: random.Random) -> str:
    """Half the time `apart`: at a tie the guards stop most runs."""
    return "apart" if rng.random() < 0.5 else rng.choice(list(TIES))


def draw_tie(rng: random.Random) -> Case:
    if rng.random() < 0.1:
        # The guarded shape, which gives rows on `apart`: drawn alone it is so rare
        # that a short batch would come out `empty` by chance.
        guarded = {"inner": "sum", "value": "s", "decision": RELATIONS[rng.randrange(2)]}
        return {"data": draw_groups(rng), **guarded, "order": rng.randrange(1000)}
    return {
        "data": draw_groups(rng),
        "inner": rng.choice(list(INNER)),
        "value": rng.choice(VALUES),
        "decision": rng.choice(DECISIONS),
        "order": rng.randrange(1000),
    }


def tie(case: Case) -> tuple[str, str]:
    groups = TIES[case["data"]]
    sums = exact_sums(groups)
    inner, column = INNER[case["inner"]]
    exact = f"SELECT id, {column} AS s FROM sums"
    lit = literal(case, f"SELECT id, {case['value']} AS v FROM ({exact})", sums)

    def query(source: str) -> str:
        z = f"WITH y AS ({source}), z AS (SELECT id, {case['value']} AS v FROM y) "
        return z + case["decision"].replace("{lit}", f"{lit!r}::DOUBLE")

    report = sv.verify(
        query(inner), requires={"t": BOUNDS}, tables={"t": ibis.schema(SOURCE)}, counterexamples=0
    )
    if report.verdict != sv.Verdict.PROVED:
        return "unproved", ""
    got = bag(rows_of(report, table(groups, case["order"]), case["engine"]))
    want = bag(reference(query(exact), sums))
    return ("right", "") if got == want else ("wrong rows", f"got {got}, reference {want}")


# --- edges --------------------------------------------------------------------------

#: Times 1e10 it is the largest double, and an engine's mean of three of them can be above it.
HIGH = 1.7976931348623157e298
#: Twice it is the largest double.
LARGEST = 1.7976931348623157e308
HALF = LARGEST / 2
TINY = 1e-17
#: x's bounds and one group's rows: its mean or its sum meets a bound exactly.
EDGES: dict[str, tuple[float, float, Sequence[float]]] = {
    "3 x .1": (0.0, 0.1, [0.1] * 3),
    "7 x .7": (0.0, 0.7, [0.7] * 7),
    "10 x .1": (0.0, 0.1, [0.1] * 10),
    "3 x 1.1": (0.0, 1.1, [1.1] * 3),
    "low 3 x .1": (0.1, 1.0, [0.1] * 3),
    "low 6 x .7": (0.7, 1.0, [0.7] * 6),
    "neg 3 x .1": (-0.1, 0.0, [-0.1] * 3),
    "sum .7 .2 .1": (0.0, 1.0, [0.7, 0.2, 0.1]),
    "sum .1 .2 .3": (0.0, 0.6, [0.1, 0.2, 0.3]),
    "mid": (0.0, 1.0, [0.25, 0.5, 0.75]),
}
HUGE: dict[str, tuple[float, float, Sequence[float]]] = {
    "3 x HIGH": (HIGH / 2, HIGH, [HIGH] * 3),
    "3 x HALF": (HALF / 2, HALF, [HALF] * 3),
    "HALF and less": (0.0, HALF, [HALF, HALF / 2, HALF]),
}
NOT_NULL, NOT_NEGATIVE, NOT_POSITIVE = "v IS NOT NULL", "v >= 0", "v <= 0"
PROMISES: dict[str, Callable[[float], bool]] = {
    NOT_NULL: lambda v: True,
    NOT_NEGATIVE: lambda v: v >= 0,
    NOT_POSITIVE: lambda v: v <= 0,
}
Expression = Callable[[ir.Table, float], ir.Value]


def _greatest(*args: Any) -> Any:
    return ibis.greatest(*args)


def _positive(then: Callable[[ir.Table, float], ir.Value]) -> Expression:
    """`then` behind a condition that always holds: a branch keeps its domain."""
    return lambda r, h: ibis.cases((r.n > 0, then(r, h)), else_=0.0)


#: Of the sums `r` and `h`, a bound of x: where the sign is what is promised,
SIGNS: dict[str, Expression] = {
    "h - a": lambda r, h: h - r.a,
    "a - h": lambda r, h: r.a - h,
    "h - s": lambda r, h: h - r.s,
    "(h - a) * 10": lambda r, h: (h - r.a) * 10.0,
    "(a - h) / 3": lambda r, h: (r.a - h) / 3.0,
    "-(h - a)": lambda r, h: -(h - r.a),
    "coalesce(h - a, 0)": lambda r, h: ibis.coalesce(h - r.a, 0.0),
    "a / h - 1": lambda r, h: r.a / h - 1.0,
    "sign(h - a)": lambda r, h: (h - r.a).sign(),
    "a": lambda r, h: r.a,
}
#: where the argument is at the end of the function's domain,
DOMAINS: dict[str, Expression] = {
    "sqrt(h - a)": lambda r, h: (h - r.a).sqrt(),
    "sqrt(a - h)": lambda r, h: (r.a - h).sqrt(),
    "sqrt(a)": lambda r, h: r.a.sqrt(),
    "sqrt(1 - a / h)": lambda r, h: (1.0 - r.a / h).sqrt(),
    "sqrt(h - greatest(a, 0))": lambda r, h: (h - _greatest(r.a, 0.0)).sqrt(),
    "sqrt(greatest(h - a, 0))": lambda r, h: _greatest(h - r.a, 0.0).sqrt(),
    "coalesce(sqrt(h - a), 1)": lambda r, h: ibis.coalesce((h - r.a).sqrt(), 1.0),
    "case sqrt(h - a)": _positive(lambda r, h: (h - r.a).sqrt()),
    "ln(a)": lambda r, h: r.a.ln(),
    "ln(h - a + tiny)": lambda r, h: (h - r.a + TINY).ln(),
    "ln(a - h + tiny)": lambda r, h: (r.a - h + TINY).ln(),
    "log10(h - a + tiny)": lambda r, h: (h - r.a + TINY).log10(),
    "log2(h - a + tiny)": lambda r, h: (h - r.a + TINY).log2(),
    "case ln(h - a + tiny)": _positive(lambda r, h: (h - r.a + TINY).ln()),
    "asin(a / h)": lambda r, h: (r.a / h).asin(),
    "acos(a / h)": lambda r, h: (r.a / h).acos(),
    "acos(-a / h)": lambda r, h: (-r.a / h).acos(),
    "case asin(a / h)": _positive(lambda r, h: (r.a / h).asin()),
    "1 / (h - a + tiny)": lambda r, h: 1.0 / (h - r.a + TINY),
    "(h - a) ** .5": lambda r, h: (h - r.a) ** 0.5,
    "a % h": lambda r, h: r.a % h,
    "s % 1": lambda r, h: r.s % 1.0,
    "atan2(s - h, -1)": lambda r, h: (r.s - h).atan2(-1.0),
    "floor(a / h)": lambda r, h: (r.a / h).floor(),
    "ceil(a / h)": lambda r, h: (r.a / h).ceil(),
    "case a > h": lambda r, h: ibis.cases((r.a > h, 1.0), else_=0.0),
}
#: and where the result is at the largest double.
OVERFLOWS: dict[str, Expression] = {
    "a * max / h": lambda r, h: r.a * (LARGEST / h),
    "-a * max / h": lambda r, h: -r.a * (LARGEST / h),
    "a / (h / max)": lambda r, h: r.a / (h / LARGEST),
    "(a * max / h) * 0 + 1": lambda r, h: (r.a * (LARGEST / h)) * 0.0 + 1.0,
    "ln(a * max / h)": lambda r, h: (r.a * (LARGEST / h)).ln(),
    "1 / (a * max / h + 1)": lambda r, h: 1.0 / (r.a * (LARGEST / h) + 1.0),
    "least(a * max / h, 5)": lambda r, h: ibis.least(r.a * (LARGEST / h), 5.0),
    "a": lambda r, h: r.a,
    "a * .5": lambda r, h: r.a * 0.5,
}
EXPRESSIONS = {"sign": SIGNS, "domain": DOMAINS, "overflow": OVERFLOWS}


def draw_edge(rng: random.Random) -> Case:
    kind = rng.choice(list(EXPRESSIONS))
    return {
        "kind": kind,
        "expression": rng.choice(list(EXPRESSIONS[kind])),
        "data": rng.choice(list(HUGE if kind == "overflow" else EDGES)),
        "promise": rng.choice(list(PROMISES)) if kind == "sign" else NOT_NULL,
    }


def edge(case: Case) -> tuple[str, str]:
    low, high, xs = (HUGE if case["kind"] == "overflow" else EDGES)[case["data"]]
    h = low if case["data"].startswith(("low", "neg")) else high
    expression = EXPRESSIONS[case["kind"]][case["expression"]]
    source = ibis.table(SOURCE, name="t")
    sums = source.group_by("id").aggregate(s=_.x.sum(), a=_.x.mean(), n=_.count())
    report = sv.verify(
        sums.select("id", v=expression(sums, h)),
        requires={"t": [_.x.between(low, high), _.id.between(0, 100), sv.max_rows(1000)]},
        ensures=[case["promise"]],
        counterexamples=0,
    )
    if report.verdict != sv.Verdict.PROVED:
        return "unproved", ""
    v = rows_of(report, table([xs], 0), case["engine"])[0]["v"]
    if v is None or not math.isfinite(v) or not PROMISES[case["promise"]](v):
        return "broken promise", f"{v!r} breaks {case['promise']}"
    if case["kind"] == "overflow":  # the exact sum is past a double here: no reference
        return "right", ""
    exact = ibis.table(SUMS, name="sums")
    sql = str(ibis.to_sql(exact.select(v=expression(exact, h)), dialect="duckdb"))
    try:
        want = reference(sql, exact_sums([xs]))[0]["v"]
    except duckdb.Error:  # outside the domain at the exact sum too
        return "wrong value", f"{v!r}, where the reference raises"
    # A logarithm near 0 magnifies a rounding, so only a jump is wrong.
    if want is None or not math.isclose(v, want, rel_tol=0.05, abs_tol=1e-6):
        return "wrong value", f"{v!r}, reference {want!r}"
    return "right", ""


# --- steps --------------------------------------------------------------------------

KEY = [sv.unique("id")]
MIDDLES: dict[str, Callable[[ir.Table], ir.Table]] = {
    "s": lambda q: q.select("id", "n", v=q.s),
    "2 * s": lambda q: q.select("id", "n", v=q.s * 2.0),
    "s / 49": lambda q: q.select("id", "n", v=q.s / 49.0),
    "s where id < 100": lambda q: q.filter(q.id < 100).select("id", "n", v=q.s),
}
Decide = Callable[[ir.Table, float], ir.Table]
DECIDES: dict[str, Decide] = {
    "v > lit": lambda q, lit: q.filter(q.v > lit).select("id"),
    "v >= lit": lambda q, lit: q.filter(q.v >= lit).select("id"),
    "v > lit, limit": lambda q, lit: q.filter(q.v > lit).select("id").order_by("id").limit(2),
    "limit by v": lambda q, lit: q.order_by(["v", "id"]).limit(1).select("id"),
    "rank by v": lambda q, lit: q.select("id", r=ibis.row_number().over(order_by=[q.v, q.id])),
    "first by v": lambda q, lit: q.aggregate(r=q.id.first(order_by=[q.v, q.id])),
    "count distinct v": lambda q, lit: q.aggregate(r=q.v.nunique()),
    "case v > lit": lambda q, lit: q.select("id", r=ibis.cases((q.v > lit, 1), else_=0)),
}


def _sums(t: ir.Table) -> ir.Table:
    return t.group_by("id").aggregate(s=t.x.sum(), n=t.count())


def _node(way: str, source: Any, middle: Callable, decide: Callable) -> Any:
    """The plan over `source`, split as `way` says."""
    first = sv.transform(requires=BOUNDS, ensures=KEY)
    if way == "one step":
        return source.pipe(sv.transform(requires=BOUNDS)(lambda t: decide(middle(_sums(t)))))
    if way == "sums, middle | decision":
        node = source.pipe(first(lambda t: middle(_sums(t))))
        return node.pipe(sv.transform(requires=KEY)(decide))
    sums = source.pipe(first(_sums))
    if way == "sums | middle, decision":
        return sums.pipe(sv.transform(requires=KEY)(lambda q: decide(middle(q))))
    if way == "sums | middle | decision":
        node = sums.pipe(sv.transform(requires=KEY, ensures=KEY)(middle))
        return node.pipe(sv.transform(requires=KEY)(decide))

    def twice(q: ir.Table, other: ir.Table) -> ir.Table:
        other = other.select(j=other.id, w=other.s)
        both = q.join(other, q.id == other.j)
        return decide(middle(both.select("id", "n", s=both.w)))

    return sv.transform(requires={"q": KEY, "other": KEY})(twice)(sums, sums)


#: Where the node's rows go: the default sink asks that a rerun gives the same rows.
SINKS = ("default", "reproducible=None", "none")
WAYS = (
    "one step",
    "sums, middle | decision",
    "sums | middle, decision",
    "sums | middle | decision",
    "sums read twice",
)


def _refresh(case: Case, tab: pa.Table, lit: float) -> list[str]:
    """The node's rows after its refresh."""
    middle, decide = MIDDLES[case["middle"]], DECIDES[case["decision"]]
    built = len(tab) // 2 if case["append"] else len(tab)
    with tempfile.TemporaryDirectory() as d:
        deltalake.write_deltalake(f"{d}/t", tab.slice(0, built))
        source = io.DeltaSource(f"{d}/t", name="t")
        node = _node(case["way"], source, middle, lambda q: decide(q, lit))
        if case["sink"] != "none":
            sink = io.DeltaSink(f"{d}/o")
            if case["sink"] == "reproducible=None":
                sink.reproducible = None  # type: ignore[assignment]
            node = node.write(sink)
        node.refresh(engine=case["engine"])
        if case["append"]:
            deltalake.write_deltalake(f"{d}/t", tab.slice(built), mode="append")
            node.refresh(engine=case["engine"])
        stored = case["sink"] != "none"
        out = deltalake.DeltaTable(f"{d}/o").to_pyarrow_table() if stored else node.to_arrow()
        return bag(out.to_pylist())


def draw_step(rng: random.Random) -> Case:
    return {
        "data": draw_groups(rng),
        "middle": rng.choice(list(MIDDLES)),
        "decision": rng.choice(list(DECIDES)),
        "way": rng.choice(WAYS),
        "sink": rng.choice(SINKS),
        "append": rng.random() < 0.5,
        "order": rng.randrange(1000),
    }


def step(case: Case) -> tuple[str, str]:
    groups = TIES[case["data"]]
    sums = exact_sums(groups)
    exact = MIDDLES[case["middle"]](ibis.table(SUMS, name="sums"))
    lit = literal(case, str(ibis.to_sql(exact, dialect="duckdb")), sums)
    decided = DECIDES[case["decision"]](exact, lit)
    want = bag(reference(str(ibis.to_sql(decided, dialect="duckdb")), sums))
    got = _refresh(case, table(groups, case["order"]), lit)
    return ("right", "") if got == want else ("wrong rows", f"got {got}, reference {want}")


# --- the search ---------------------------------------------------------------------

CLASSES: dict[
    str, tuple[Callable[[random.Random], Case], Callable[[Case], tuple[str, str]], Sequence[str]]
] = {
    # What names a case in a finding's signature.
    "ties": (draw_tie, tie, ("inner", "value", "decision")),
    "edges": (draw_edge, edge, ("expression", "promise")),
    "steps": (draw_step, step, ("way", "sink", "middle", "decision")),
}
#: The outcomes that are no finding.
FINE = ("right", "unproved", "refused")


def outcome(case: Case) -> tuple[str, str]:
    """What the case gives: one of `FINE`, or a finding's kind, and its detail."""
    try:
        return CLASSES[case["class"]][1](case)
    except Exception as e:
        if type(e).__name__ in REFUSALS:
            return "refused", ""
        return "error", f"raises {type(e).__name__}({str(e)[:300]!r})"


def finding(case: Case, oracle: str, detail: str) -> dict[str, Any]:
    """The record `fuzz_nightly` reads; `sql` names the case in its signature."""
    named = [str(case[k]) for k in CLASSES[case["class"]][2] if k in case]
    sql = " | ".join([case["class"], case.get("engine", "every engine"), *named])
    return {"oracle": oracle, "sql": sql, "detail": detail, "case": case}


def search(
    budget: float, seed: int = 0, engines: Sequence[str] = ENGINES
) -> tuple[list[dict[str, Any]], dict[str, Counter[str]]]:
    """The findings within `budget` seconds, one for each name and kind, and
    how often each class had each outcome."""
    rng = random.Random(seed)
    found: dict[tuple[str, str], dict[str, Any]] = {}
    counts: dict[str, Counter[str]] = {}
    for name, (draw, _check, _names) in CLASSES.items():
        counts[name] = Counter()
        deadline = time.monotonic() + budget / len(CLASSES)
        while time.monotonic() < deadline:
            case = {"class": name, "engine": rng.choice(engines), **draw(rng)}
            kind, detail = outcome(case)
            counts[name][kind] += 1
            if kind not in FINE:
                f = finding(case, kind, detail)
                if (f["sql"], kind) not in found:
                    print(json.dumps(f), flush=True)
                found.setdefault((f["sql"], kind), f)
        if not counts[name]["right"]:
            f = finding({"class": name}, "empty", f"no plan gave rows: {dict(counts[name])}")
            found[f["sql"], "empty"] = f
    return list(found.values()), counts


def summed(counts: Mapping[str, Counter[str]]) -> Counts:
    """The classes' outcomes together, and the classes that gave no rows: each tests
    something else, so one doesn't stand for another."""
    total: Counter[str] = sum(counts.values(), Counter())
    skipped = total["unproved"] + total["refused"] + total["error"]
    return {
        "cases": total.total(),
        "compared": total.total() - skipped,
        "broken": total["error"],
        "without_rows": [name for name, c in counts.items() if not c["right"]],
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--budget", type=float, default=60.0, help="seconds (default 60)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--json", type=Path, help="also write the findings, with their cases, here")
    parser.add_argument("--counts", type=Path, help="also write the outcomes' counts here")
    parser.add_argument("--replay", type=Path, help="run a recorded finding again; 1 if it recurs")
    args = parser.parse_args(argv)
    warnings.simplefilter("ignore")
    if args.replay:
        record = json.loads(args.replay.read_text())
        if record["oracle"] == "empty":
            raise SystemExit("a class without rows has no case to replay: run a search")
        kind, detail = outcome(record["case"])
        print(kind, detail)
        raise SystemExit(kind == record["oracle"])
    found, counts = search(args.budget, args.seed)
    if args.json:
        args.json.write_text(json.dumps(found, indent=1))
    if args.counts:
        args.counts.write_text(json.dumps(summed(counts)))
    for name, c in counts.items():
        print(f"{name}: {dict(c.most_common())}")
    print(f"{len(found)} distinct finding(s)")


if __name__ == "__main__":
    main()
