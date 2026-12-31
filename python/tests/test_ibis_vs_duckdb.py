"""The Ibis frontend refines Ibis on DuckDB (D74): random expressions over random tables
with NULLs and edge values, where the reference gives a value, give Ibis's DuckDB backend's
value too, on Lean and on DuckDB running the written plan.

A seeded, small differential: a plan the checker refuses, or one the reference raises on
(D74 lets Ibis give a value there), is skipped. The expressions leave out D74 rows 1 and 2:
no cast of a double or decimal to an integer (R9, D54), and `//` only of
operands below 2⁵³ in magnitude (ruling 294). Two skips are of a case where the reference
gives a value, each by its cause: row 3, a decimal `+`, `-` or `*` where Ibis on DuckDB
raises (ruling 297), and row 11, an integer `+`, `-` or `*` that Ibis on DuckDB computes at
its operands' width, below the type Ibis infers (ruling 465). Any other raise of Ibis on
DuckDB alone fails. Row 4, a cast to `timestamp(0)` or `timestamp(3)` (D61, ruling 421), is
never generated: the expressions cast to no timestamp. Tests of their own cover `//`, the
decimals and the narrow integers at the edge, and `test_timestamp_precisions.py` row 4. The
expressions build none of rows 5 to 10, 12 and 13 (`test_ibis_d74_rows.py`): no
`epoch_seconds` and no `mean`; nor one of row 23, which each case asserts."""

import datetime as dt
import json
import math
import random
import re
import subprocess
from decimal import Decimal as D
from typing import Any

import duckdb
import ibis
import ibis.expr.operations as ops
import pyarrow as pa
import pytest

from sverify._lean_eval import LeanRaised, inline_tables, lean_values
from sverify.engine import written_plan
from sverify.ibis_substrait import to_substrait_json
from sverify.plan_json import Unsupported
from sverify_dev import slt
from sverify_duckdb import engine as duckdb_engine
from test_ibis_parentheses import loses_parentheses

pytestmark = pytest.mark.backend("duckdb")

#: How many random expressions the test draws.
CASES = 100


def _table(rng: random.Random) -> pa.Table:
    def pick(edge, gen):
        return [
            None if rng.random() < 0.15 else rng.choice(edge) if rng.random() < 0.4 else gen()
            for _ in range(7)
        ]

    return pa.table(
        {
            "g": pa.array(pick([0, 1], lambda: rng.randint(0, 2)), pa.int64()),
            "i": pa.array(
                pick([0, 1, -1, 2**53 + 1, -(2**63)], lambda: rng.randint(-1000, 1000)), pa.int64()
            ),
            "x": pa.array(
                pick([0.0, -0.0, 1.5, math.nan, math.inf], lambda: rng.uniform(-100, 100))
            ),
            "d": pa.array(
                [
                    None if v is None else D(f"{v}e-2")
                    for v in pick([0, 1, -1, 10**10 - 1], lambda: rng.randint(-9999, 9999))
                ],
                pa.decimal128(10, 2),
            ),
            "s": pa.array(pick(["", "a", "héllo", " b "], lambda: rng.choice(["ab", "xyz", "l"]))),
            "t": pa.array(
                [
                    None if v is None else dt.date(1970, 1, 1) + dt.timedelta(days=v)
                    for v in pick([0, -719162, 2932800], lambda: rng.randint(-20000, 20000))
                ],
                pa.date32(),
            ),
            "b": pa.array(pick([True, False], lambda: rng.random() < 0.5)),
            "n": pa.array(pick([127, -128, 0, 1], lambda: rng.randint(-128, 127)), pa.int8()),
        }
    )


T = ibis.table(ibis.Schema.from_pyarrow(_table(random.Random(0)).schema), name="t")


def _expr(rng: random.Random, ty: str, depth: int) -> Any:
    col = {"int": T.i, "dbl": T.x, "dec": T.d, "str": T.s, "date": T.t, "bool": T.b, "i8": T.n}
    if depth == 0 or ty == "i8" or rng.random() < 0.3:
        return col[ty]

    def a(t: str = ty) -> Any:
        return _expr(rng, t, depth - 1)

    rules = {
        "int": [
            lambda: a() + a(),
            lambda: a() - a(),
            lambda: a() * 2,
            lambda: a("i8") + a("i8"),
            lambda: a("i8") - 100,
            lambda: a("i8") * 2,
            lambda: (a() % 1000) // (a() % 7),
            lambda: a() % 3,
            lambda: -a(),
            lambda: a().abs(),
            lambda: a().fill_null(0),
            lambda: ibis.ifelse(a("bool"), a(), a()),
            lambda: a("str").length(),
            lambda: a("str").find("a"),
            lambda: a("date").year(),
            lambda: a("date").day_of_week.index(),
            lambda: a("str").find_in_set(["a", "ab"]),
        ],
        "dbl": [
            lambda: a() + a(),
            lambda: a() * a(),
            lambda: a().abs(),
            lambda: a().round(1),
            lambda: a("dec").cast("float64"),
            lambda: a().fill_null(0.0),
            lambda: ibis.least(a(), a()),
        ],
        "dec": [
            lambda: a() * a(),
            lambda: a() * 2,
            lambda: a() + a(),
            lambda: a() - a(),
            lambda: -a(),
            lambda: a().abs(),
            lambda: a().fill_null(D("0.00")),
            lambda: ibis.ifelse(a("bool"), a(), a()),
        ],
        "str": [
            lambda: a().upper(),
            lambda: a().strip(),
            lambda: a().substr(1, 2),
            lambda: a() + a(),
            lambda: a().lpad(4, "*"),
            lambda: a().right(2),
            lambda: a().fill_null("n"),
        ],
        "date": [
            lambda: a() + ibis.interval(days=31),
            lambda: a().truncate("M"),
            lambda: a().fill_null(ibis.date(2000, 1, 1)),
        ],
        "bool": [
            lambda: a("int") < a("int"),
            lambda: a("dec") == a("dec"),
            lambda: a("str") == a("str"),
            lambda: a("int").isin([0, 1]),
            lambda: a("dbl").isnan(),
            lambda: ~a("dbl").isnan(),
            lambda: a("int").isnull(),
            lambda: ~a(),
            lambda: a() & a(),
            lambda: a() | a(),
            lambda: a("str").contains("a"),
            lambda: a("str").like("a%"),
        ],
    }
    return rng.choice(rules[ty])()


def _shape(rng: random.Random) -> Any:
    ty = rng.choice(["int", "dbl", "dec", "str", "date", "bool"])
    e = _expr(rng, ty, rng.randint(1, 3))
    k = rng.random()
    if k < 0.5:
        return T.select(r=e)
    if k < 0.7:
        return T.filter(_expr(rng, "bool", 2)).select("g")
    agg = rng.choice(["count", "min", "max"] + (["sum"] if ty in ("int", "dec") else []))
    return T.group_by("g").aggregate(r=getattr(e, agg)())


#: What Ibis on DuckDB raises on a decimal `+`, `-` or `*` where the reference gives the exact
#: result (D74 row 3, ruling 297): its own result cast (IB-6), or DuckDB's
#: 18-digit product (duckdb-decimal-arith).
RULING_297 = (
    "Decimal value does not fit in precision",
    "Rescaling Decimal value would cause data loss",
    "Overflow in multiplication of DECIMAL(18)",
)


def _ruling_297(expr: Any, err: Exception) -> bool:
    """Whether `err` is one of D74 row 3's, raised by an expression that holds a
    decimal `+`, `-` or `*`."""
    arith = expr.op().find((ops.Add, ops.Subtract, ops.Multiply))
    return any(n.dtype.is_decimal() for n in arith) and any(m in str(err) for m in RULING_297)


#: What DuckDB raises on an integer `+`, `-` or `*` computed at its operands' width
#: (duckdb-coerce-int-literal-width).
NARROW = re.compile(r"Overflow in (addition|subtraction|multiplication) of INT(8|16|32) ")


def _ruling_465(expr: Any, err: Exception) -> bool:
    """Whether `err` is D74 row 11's, raised by an expression with an integer `+`, `-` or
    `*` whose operand is narrower than the type Ibis infers for it."""
    arith = expr.op().find((ops.Add, ops.Subtract, ops.Multiply))
    wider = any(
        n.dtype.is_integer() and any(x.dtype.nbytes < n.dtype.nbytes for x in (n.left, n.right))
        for n in arith
    )
    return wider and NARROW.search(str(err)) is not None


def _rows(t: pa.Table) -> list[tuple]:
    return [tuple(r.values()) for r in t.to_pylist()]


def _key(v: object) -> tuple:
    if v is None:
        return (0,)
    if isinstance(v, float) and math.isnan(v):
        return (1,)
    if isinstance(v, float | D) and not isinstance(v, bool):
        return (2, round(float(v), 6) + 0.0)
    if isinstance(v, dt.date):
        return (
            3,
            dt.datetime(v.year, v.month, v.day).isoformat()
            if not isinstance(v, dt.datetime)
            else v.isoformat(),
        )
    return (4, repr(v))


def _bag(rows: list[tuple]) -> list[tuple]:
    return sorted((tuple(_key(v) for v in r) for r in rows), key=repr)


@pytest.mark.parametrize("seed", range(CASES))
def test_the_ibis_frontend_gives_ibis_on_duckdbs_values(seed):
    rng = random.Random(seed)
    expr = _shape(rng)  # builds for every seed: a failure here is a regression
    assert not loses_parentheses(expr)  # D74 row 23: a rule that builds one tests nothing here
    data = _table(random.Random(10_000 + seed))
    # The reference first: where it gives a value, Ibis on DuckDB must give it too.
    try:
        plan = to_substrait_json(expr)
        lean = _rows(
            slt._as_table(
                lean_values(json.dumps(inline_tables(json.loads(plan), {"t": _rows(data)}))),
                expr.schema().to_pyarrow(),
            )
        )
    except (Unsupported, LeanRaised, subprocess.CalledProcessError):
        pytest.skip("refused, or the reference raises")
    con = duckdb.connect()
    con.register("t", data)
    try:
        want = _rows(ibis.duckdb.from_connection(con).to_pyarrow(expr))
    except (duckdb.Error, OverflowError, pa.ArrowInvalid) as err:
        if _ruling_297(expr, err):
            pytest.skip("Ibis on DuckDB raises on a decimal + - * (D74, ruling 297)")
        if _ruling_465(expr, err):
            pytest.skip("Ibis on DuckDB raises below its integer result type (D74, ruling 465)")
        pytest.fail(f"Ibis on DuckDB raises where the reference gives {lean}: {err}")
    assert _bag(lean) == _bag(want), ibis.to_sql(expr, dialect="duckdb")
    ran = _rows(duckdb_engine.run(written_plan(plan), {"t": data}))
    assert _bag(ran) == _bag(want), ibis.to_sql(expr, dialect="duckdb")


def test_the_ibis_frontend_reads_nearly_every_seed():
    """The test above skips a seed the frontend refuses; a regression that refuses
    them all would skip all of them. A floor on the seeds it reads (#4360, V82)."""
    read = 0
    for seed in range(CASES):
        try:
            to_substrait_json(_shape(random.Random(seed)))
            read += 1
        except Unsupported:
            pass
    assert read >= 0.9 * CASES, f"the frontend reads only {read} of {CASES} seeds"


def test_isnan_of_null_is_null_as_on_ibis_duckdb():
    """`isnan()` of NULL is NULL, as Ibis on DuckDB computes it, so `~isnan()` drops the
    NULL rows a filter on it drops there (D74)."""
    data = pa.table({"x": [1.5, math.nan, None, -0.0]})
    t = ibis.table({"x": "float64"}, name="t")
    con = duckdb.connect()
    con.register("t", data)
    for expr in (t.select(r=t.x.isnan()), t.filter(~t.x.isnan()).select("x")):
        want = _rows(ibis.duckdb.from_connection(con).to_pyarrow(expr))
        plan = to_substrait_json(expr)
        lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"t": _rows(data)})))
        assert _bag(lean) == _bag(want)
    assert _bag(want) == _bag([(1.5,), (-0.0,)])


def test_an_isnan_contract_on_a_nullable_column_names_the_spelling():
    """A NULL makes `~_.v.isnan()` NULL, so on a column that may be NULL it is not
    proved, and the report says how to write it; that spelling is proved."""
    from ibis import _

    import sverify as sv

    c = sv.connect()
    c.put("m", pa.table({"v": [1.0, None, 0.5]}))
    m = c.table("m")
    report = sv.verify(m.select("v"), ensures=[~_.v.isnan()])
    (unproved,) = report.unproved
    assert "`(~_.v.isnan()).fill_null(True)`" in unproved.why
    kept = m.filter((~m.v.isnan()).fill_null(True)).select("v")
    assert sv.verify(kept, ensures=[(~_.v.isnan()).fill_null(True)]).verdict == sv.Verdict.PROVED


def test_floor_division_is_ibis_on_duckdbs_below_two_to_the_53_and_exact_past_it():
    """D74 row 2, `//` (ruling 294): Ibis on DuckDB divides in doubles, so it agrees
    with the exact floor wherever both operands are below 2⁵³ in magnitude and may round
    where one is at or past it, as `2⁵³ // (2⁵³ + 1)` shows; the frontend is exact."""
    edge = [2**53 - 1, 2**53, 2**53 + 1]
    edge += [-v for v in edge]
    rows = [(a, b) for a in edge for b in (1, 3, -7)]
    rows += [(a, b) for a in (1, 3, -7) for b in edge] + [(a, b) for a in edge for b in edge]
    data = pa.table({"a": pa.array([r[0] for r in rows]), "b": pa.array([r[1] for r in rows])})
    t = ibis.table({"a": "int64", "b": "int64"}, name="t")
    expr = t.select(r=t.a // t.b)
    con = duckdb.connect()
    con.register("t", data)
    ibis_r = [r[0] for r in _rows(ibis.duckdb.from_connection(con).to_pyarrow(expr))]
    plan = json.loads(to_substrait_json(expr))
    lean = [r[0] for r in lean_values(json.dumps(inline_tables(plan, {"t": rows})))]
    assert lean == [a // b for a, b in rows]
    small = [i for i, (a, b) in enumerate(rows) if abs(a) < 2**53 and abs(b) < 2**53]
    assert [ibis_r[i] for i in small] == [lean[i] for i in small]
    assert ibis_r[rows.index((2**53, 2**53 + 1))] == 1 and lean[rows.index((2**53, 2**53 + 1))] == 0


def test_decimal_arithmetic_is_ibis_on_duckdbs_where_it_gives_a_value_and_exact_where_it_raises():
    """D74 row 3 (ruling 297): a decimal sum, difference or product that fits Ibis's
    type for it (`decimal(15,2)` here, its operands' highest-precedence type) is the same on Ibis
    on DuckDB, on Lean and on DuckDB running the written plan. Past that type Ibis's own result
    cast raises (IB-6), and past 18 digits DuckDB's product does; the frontend gives the exact
    result, a product at scale s₁ + s₂."""
    t = ibis.table({"d": "decimal(15,2)"}, name="t")
    exprs = {"d * d": t.d * t.d, "d + d": t.d + t.d, "1 - d": 1 - t.d, "-d": -t.d}
    big = D("9999999999999.99")
    cases = [  # (expression, d, the exact result, what Ibis on DuckDB raises or None)
        ("d * d", D("2.00"), D("4.0000"), None),
        ("d * d", D("3000000.00"), D("9000000000000.0000"), None),
        ("d + d", D("2.00"), D("4.00"), None),
        ("1 - d", D("2.00"), D("-1.00"), None),
        ("-d", -big, big, None),
        ("d * d", D("12.34"), D("152.2756"), "Rescaling Decimal value would cause data loss"),
        ("d + d", -big, 2 * -big, "Decimal value does not fit in precision 15"),
        ("1 - d", -big, 1 + big, "Decimal value does not fit in precision 15"),
        ("d * d", D("30000000.00"), D("900000000000000.0000"), RULING_297[2]),
    ]  # fmt: skip
    for name, d, exact, raises in cases:
        data = pa.table({"d": pa.array([d], pa.decimal128(15, 2))})
        expr = t.select(r=exprs[name])
        plan = to_substrait_json(expr)
        (lean,) = lean_values(json.dumps(inline_tables(json.loads(plan), {"t": [(d,)]})))
        (ran,) = _rows(duckdb_engine.run(written_plan(plan), {"t": data}))
        assert lean[0] == ran[0] == exact, (name, d)
        con = duckdb.connect()
        con.register("t", data)
        if raises is None:
            (got,) = _rows(ibis.duckdb.from_connection(con).to_pyarrow(expr))
            assert got[0] == exact, (name, d)
        else:
            with pytest.raises((duckdb.Error, pa.ArrowInvalid), match=re.escape(raises)):
                ibis.duckdb.from_connection(con).to_pyarrow(expr)
