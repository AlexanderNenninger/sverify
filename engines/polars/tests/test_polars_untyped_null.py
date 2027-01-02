"""A NULL read out of a struct or a list that the query builds has no type until something gives
it one (#7087, ruling 693). It was an integer, so the run stopped beside another type, after the
report said `proved`."""

from collections.abc import Callable
from typing import Any

import ibis
import polars as pl
import pyarrow as pa
import pytest

import sverify as sv
from sverify.engine import written_plan
from sverify_polars import engine, expr

S = pa.struct([("p", pa.string()), ("q", pa.int64()), ("l", pa.list_(pa.string()))])
ROWS: list[dict[str, Any]] = [
    {"a": 1, "g": 1, "s": {"p": "x", "q": 1, "l": ["u"]}, "b": b"\x00"},
    {"a": 2, "g": 1, "s": None, "b": None},
    {"a": 3, "g": 2, "s": {"p": None, "q": None, "l": []}, "b": b""},
]
TYPES = pa.schema([("a", pa.int64()), ("g", pa.int64()), ("s", S), ("b", pa.binary())])
T = ibis.table(ibis.schema(TYPES), name="t")
#: NULL on every row: `p` and `q` have no type in the plan, and nor do the elements of `l`.
BUILT = ibis.literal({"p": None, "q": None, "l": []}, type=T.s.type())
NULL: Any = ibis.cases((T.a < 9, BUILT), else_=BUILT)
#: The same as columns of a subquery.
N: Any = T.select("a", "g", "s", "b", n=NULL.p, i=NULL.q).filter(ibis._.a < 9)


def over(t: Any, **frame: Any) -> Any:
    return ibis.window(group_by=t.g, order_by=t.a, **frame)


def _after_a_window() -> Any:
    """`n` is read by a window, and typed by a `UNION ALL` after it."""
    w = N.select("a", "n", "b", m=N.n.max().over(over(N)))
    return w.select("a", "n").union(T.select("a", n=T.s.p))


NONE = [None, None, None]
#: Each query and its column `o`, by `a`, or by `g` and then the values.
QUERIES: dict[str, tuple[Callable[[], Any], list[Any]]] = {
    "coalesce": (lambda: T.select("a", o=ibis.coalesce(NULL.p, T.s.p)), ["x", None, None]),
    "case": (lambda: T.select("a", o=ibis.cases((T.a < 2, NULL.p), else_="k")), [None, "k", "k"]),
    "equal": (lambda: T.select("a", o=NULL.p == T.s.p), NONE),
    "an element": (lambda: T.select("a", o=ibis.coalesce(NULL.l[0], T.s.p)), ["x", None, None]),
    "alone": (lambda: T.select("a", o=NULL.p), NONE),
    "a column": (lambda: N.select("a", o=ibis.coalesce(N.n, N.s.p)), ["x", None, None]),
    "a list": (
        lambda: N.select("a", o=ibis.array([N.n, N.s.p])),
        [[None, "x"], [None] * 2, [None] * 2],
    ),
    "min": (lambda: N.group_by("g").agg(o=N.n.min()), [None, None]),
    "max": (lambda: N.group_by("g").agg(o=N.i.max()), [None, None]),
    "sum": (lambda: N.group_by("g").agg(o=N.i.sum()), [None, None]),
    "count": (lambda: N.group_by("g").agg(o=N.n.count()), [0, 0]),
    "a maximum's type": (
        lambda: N.group_by("g").agg(o=N.n.max()).filter(ibis._.g > 1).select("g", o=ibis._.o),
        [None],
    ),
    "a key": (lambda: N.group_by("n").agg(o=N.a.sum()).select(a="n", o="o"), [6]),
    "max over": (lambda: N.select("a", o=N.n.max().over(over(N))), NONE),
    "sum over": (lambda: N.select("a", o=N.i.sum().over(over(N))), NONE),
    "count over": (lambda: N.select("a", o=N.n.count().over(over(N))), [0, 0, 0]),
    "first over": (lambda: N.select("a", o=N.n.first().over(over(N))), NONE),
    "ranked by it": (
        lambda: N.select("a", o=ibis.rank().over(ibis.window(order_by=N.i))),
        [0, 0, 0],
    ),
    "a range over it": (
        lambda: N.select("a", o=N.a.sum().over(ibis.window(order_by=N.i, range=(-1, 1)))),
        [6, 6, 6],
    ),
    "lag": (lambda: N.select("a", o=N.n.lag().over(over(N))), NONE),
    "lag, a text": (lambda: N.select("a", o=N.n.lag(1, "k").over(over(N))), ["k", None, "k"]),
    "lead, a text": (lambda: N.select("a", o=N.n.lead(1, "k").over(over(N))), [None, "k", "k"]),
    "lag, a number": (lambda: N.select("a", o=N.i.lag(1, 7).over(over(N))), [7, None, 7]),
    "an opaque column": (
        lambda: N.select("a", "n", o="b", m=N.n.max().over(over(N))),
        [b"\x00", None, b""],
    ),
    "typed after a window": (
        lambda: _after_a_window().select("a", o="n"),
        [None, "x", *[None] * 4],
    ),
}


def _rows(table: pa.Table) -> list[Any]:
    by = table.column_names[0]
    return [
        r["o"]
        for r in sorted(table.to_pylist(), key=lambda r: (r[by] is None, r[by] or 0, str(r["o"])))
    ]


@pytest.mark.parametrize("rows", [ROWS, []], ids=["rows", "no rows"])
@pytest.mark.parametrize("name", QUERIES)
def test_an_untyped_null_meets_any_type(name: str, rows: list[dict[str, Any]]) -> None:
    make, want = QUERIES[name]
    data = pa.Table.from_pylist(rows, TYPES)
    con = sv.connect()
    con.put("t", data)
    report = sv.verify(make())
    assert report.verdict == sv.Verdict.PROVED
    out = report.run(con, "polars")
    assert _rows(out) == (want if rows else [])
    assert ibis.schema(out.schema)["o"].copy(nullable=True) == report.output["o"].copy(
        nullable=True
    )
    assert report.internal_plan is not None
    lazy = engine.to_lazy(written_plan(report.internal_plan), {"t": data})
    for executor in ("in-memory", "streaming"):
        assert _rows(lazy.collect(engine=executor).to_arrow()) == (want if rows else []), executor


def test_a_function_that_takes_no_untyped_null_is_refused_before_the_run() -> None:
    day = ibis.literal({"d": None}, type="struct<d: date>")
    either: Any = ibis.cases((T.a < 9, day), else_=day)
    route = sv.verify(T.select("a", o=either.d.year())).route("polars")
    assert route.refused
    assert "date_part of Null" in route.why


F0, F1 = ({"selection": {"directReference": {"structField": {"field": i}}}} for i in (0, 1))
DAY = {"literal": {"intervalDayToSecond": {"days": 1}}}
EPOCH = {"literal": {"precisionTimestamp": {"precision": 6, "value": "0"}}}


def _text(s: str) -> dict:
    return {"literal": {"string": s}}


ONE = {"literal": {"i64": "1"}}
#: A value of each type that a function takes.
VALUES: dict[Any, Any] = {pl.String: "ab", pl.Int64: 2, pl.Float64: 0.5, pl.Boolean: True}
VALUES |= {expr.US: 10**15, pl.Date: 20_000}
TEXT, WHOLE, DOUBLE = pl.String, pl.Int64, pl.Float64
#: Each scalar function that reads an untyped NULL at a type of its own: its arguments, and the
#: types of its columns.
FUNCTIONS: list[tuple[str, list[dict], list[Any]]] = [
    *((f, [F0], [TEXT]) for f in ("upper", "lower", "reverse", "ascii", "character_length")),
    *((f, [F0], [TEXT]) for f in ("octet_length", "strlen")),
    *((f, [F0, F1], [TEXT, TEXT]) for f in ("strpos", "starts_with", "ends_with", "str_concat")),
    *((f, [F0, F1], [TEXT, TEXT]) for f in ("btrim", "ltrim", "rtrim")),
    ("repeat", [F0, F1], [TEXT, WHOLE]),
    ("substring", [F0, F1], [TEXT, WHOLE]),
    ("substring", [F0, F1, ONE], [TEXT, WHOLE]),
    *((f, [F0, _text("a%")], [TEXT]) for f in ("like", "ilike")),
    ("replace", [F0, _text("a"), F1], [TEXT, TEXT]),
    ("regexp_extract", [F0, _text("a(b)"), ONE], [TEXT]),
    ("regexp_replace", [F0, _text("a"), _text("c")], [TEXT]),
    ("not", [F0], [pl.Boolean]),
    *((f, [F0], [DOUBLE]) for f in ("floor", "ceil", "round", "abs")),
    *((f, [F0], [DOUBLE]) for f in (*expr.FMATH_NATIVE, *expr.FMATH_LOGS)),
    ("round", [F0, ONE], [DOUBLE]),
    *((f, [F0, F1], [DOUBLE, DOUBLE]) for f in ("add", "multiply", "divide", "power", "atan2")),
    ("strftime", [F0, _text("%Y")], [expr.US]),
    ("date_bin", [DAY, F0, EPOCH], [expr.US]),
    ("date_diff", [F0, F1], [pl.Date, pl.Date]),
]


def _column(t: Any, value: Any) -> pl.Series:
    held = pl.Int32 if t == pl.Date else pl.Int64 if t == expr.US else t
    return pl.Series([value] * 3, dtype=held).cast(t)


def _call(name: str, args: list[dict], columns: list[pl.Series], executor: Any) -> Any:
    """The values of a call over `columns`, and whether it raises an issue."""
    call = {"functionReference": 1, "arguments": [{"value": a} for a in args]}
    binds: expr.Binds = []
    out = expr.Exprs({1: name}, [c.dtype for c in columns], binds=binds)({"scalarFunction": call})
    lf = pl.LazyFrame({f"c{i}": c for i, c in enumerate(columns)})
    for column, e in binds:
        lf = lf.with_columns(e.alias(column))
    flags = [i.flag.alias(f"i{k}") for k, i in enumerate(out.issues)]
    got = lf.with_columns(out.expr.alias("o"), *flags).collect(engine=executor)
    assert got["o"].dtype == out.dtype
    return got["o"].to_list(), any(got[f"i{k}"].any() for k in range(len(flags)))


@pytest.mark.parametrize("executor", ["in-memory", "streaming"])
@pytest.mark.parametrize(
    ("name", "args", "types"), FUNCTIONS, ids=[f"{f}/{len(a)}" for f, a, _ in FUNCTIONS]
)
def test_a_function_reads_an_untyped_null_at_its_type(
    name: str, args: list[dict], types: list[Any], executor: str
) -> None:
    """NULL in each place, and in both: what a typed NULL gives (ruling 693, A4)."""
    places = [{i} for i in range(len(types))] + [set(range(len(types)))]
    for nulls in places:
        typed = [_column(t, None if i in nulls else VALUES[t]) for i, t in enumerate(types)]
        untyped = [c.cast(pl.Null) if i in nulls else c for i, c in enumerate(typed)]
        got = _call(name, args, untyped, executor)
        assert got == _call(name, args, typed, executor), nulls
        assert got[0] == [None] * 3, nulls
