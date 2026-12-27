"""Polars runs decimal plans as the reference computes them (#27).

Each decimal operation's written plan runs on Polars and on DuckDB, and both
give `Rel.eval`'s rows: decimals exactly, at their scale, doubles as Lean
prints them. Where Polars's own choice differs from the reference's
(polars-decimal-arith, polars-decimal-casts), these cases are the ones that
tell them apart: halves, a product's scale, an `AVG`'s rounding.
"""

import json
import math
import random
from decimal import Decimal as D

import ibis
import polars as pl
import pyarrow as pa
import pytest

import sverify as sv
from _repo import needs_repo
from sverify._lean_eval import inline_tables, lean_values
from sverify.engine import connect, put_table, run_plan, substrait_json, written_plan
from sverify.ibis_substrait import to_substrait_json
from sverify_polars import engine as polars_engine
from sverify_polars import expr, shims

TABLES = {
    "t": pa.table(
        {
            "a": pa.array(
                [D("12.35"), D("-0.05"), D("-12.35"), None, D("0.25")], pa.decimal128(10, 2)
            ),
            "b": pa.array(
                [D("1.5"), D("2.5"), D("-3.5"), D("3.0"), D("-0.5")], pa.decimal128(5, 1)
            ),
            "c": pa.array(
                [D("12.350"), D("0.001"), D("-12.345"), D("1.000"), None], pa.decimal128(7, 3)
            ),
            "i": pa.array([3, -7, 2, 0, None], pa.int64()),
            "f": pa.array([0.125, -2.675, 0.145, 2.5, 0.625], pa.float64()),
        }
    ),  # fmt: skip
    "g": pa.table(
        {
            "k": pa.array([1, 1, 1, 2, 2, 3, 4, 4, 4, 4], pa.int64()),
            "x": pa.array(
                [
                    D("0.01"),
                    D("0.01"),
                    D("0.00"),
                    D("-0.05"),
                    None,
                    None,
                    D("0.01"),
                    D("0.00"),
                    D("0.00"),
                    D("0.00"),
                ],
                pa.decimal128(10, 2),
            ),
        }
    ),  # fmt: skip
    "w": pa.table({"x": pa.array([D("9" * 19 + ".00"), D("1.00")], pa.decimal128(21, 2))}),
}
ROWS = {name: [tuple(r.values()) for r in t.to_pylist()] for name, t in TABLES.items()}
T = ibis.table({"a": "decimal(10,2)", "b": "decimal(5,1)", "c": "decimal(7,3)",
                "i": "int64", "f": "float64"}, name="t")  # fmt: skip
G = ibis.table({"k": "int64", "x": "decimal(10,2)"}, name="g")

CASES: dict[str, str | ibis.Table] = {
    # Exact, at the larger scale (`+`, `-`) and the sum of the scales (`×`):
    # Polars's product would round to the larger scale, half to even.
    "add": "SELECT a + b AS r FROM t",
    "add of scales 2 and 3": "SELECT a + c AS r FROM t",
    "subtract": "SELECT a - b AS r FROM t",
    "multiply": "SELECT a * b AS r FROM t",
    "multiply of scales 2 and 3": "SELECT a * c AS r FROM t",
    "multiply by an integer": "SELECT a * i AS r FROM t",
    "multiply three": "SELECT a * b * c AS r FROM t",
    "add an integer": "SELECT a + i AS r FROM t",
    # A NULL dividend over a zero divisor is NULL, not a division by zero (#2677).
    "modulus by an integer": "SELECT a % i AS r FROM t",
    "negate": "SELECT -a AS r FROM t",
    "abs": T.select(r=T.a.abs()),
    # Compared exactly, across scales and with integers.
    "greater": "SELECT a > b AS r FROM t",
    "equal across scales": "SELECT a = c AS r, a < c AS s FROM t",
    "compare with an integer": "SELECT a > i AS r, a = 0 AS s FROM t",
    "compare with a literal": "SELECT a = CAST('12.35' AS DECIMAL(10,2)) AS r FROM t",
    # A literal past Python's 28 default digits keeps all of them (#2673).
    "a literal past 28 digits": (
        "SELECT a + CAST('17014118346046923173168730371588410.57' AS DECIMAL(37, 2)) AS r FROM t"
    ),
    "a literal of 38 digits": (
        "SELECT CAST('-999999999999999999999999999999999999.99' AS DECIMAL(38, 2)) AS r, a FROM t"
    ),
    "filter": "SELECT a FROM t WHERE a * b > 1",
    # Casts: a smaller scale rounds half away from zero (Polars: to even),
    # an integer truncates, a double is `round(x · 10ˢ)` in doubles.
    "to a smaller scale": T.select(r=T.a.cast("decimal(10, 1)"), s=T.c.cast("decimal(7, 2)")),
    "to a larger scale": T.select(r=T.a.cast("decimal(12, 4)")),
    "to an integer": T.select(r=T.a.cast("int64"), s=T.c.cast("int64")),
    "integer to decimal": "SELECT CAST(i AS DECIMAL(10,2)) AS r FROM t",
    "to a double": "SELECT CAST(a AS DOUBLE) AS r, CAST(c AS DOUBLE) AS s FROM t",
    "double to decimal": (
        "SELECT CAST(f AS DECIMAL(10,2)) AS r, CAST(f AS DECIMAL(10,1)) AS s FROM t"
    ),
    # One scale: the integer path.
    "case": "SELECT CASE WHEN i > 0 THEN a ELSE -a END AS r FROM t",
    "coalesce": T.select(r=T.a.fill_null(0) + T.b),
    "greatest": "SELECT greatest(a, CAST(1 AS DECIMAL(10,2))) AS r FROM t",
    # Aggregates: `SUM` exact, `AVG` at scale + 4, half away from zero.
    "sum min max": "SELECT sum(a) AS s, min(a) AS lo, max(c) AS hi, count(a) AS n FROM t",
    "sum of a product": "SELECT sum(a * b) AS s FROM t",
    "grouped": G.group_by("k").aggregate(
        v=G.x.mean(), s=G.x.sum(), n=G.x.count(), lo=G.x.min(), hi=G.x.max()
    ),
    "avg of everything": G.aggregate(v=G.x.mean()),
    "sum distinct": "SELECT sum(DISTINCT x) AS s FROM g",
    # Windows: `SUM` and `AVG` (the frame's `SUM` by its `COUNT`).
    "avg over a window": G.select("k", "x", v=G.x.mean().over(group_by="k")),
    "running sum": G.select(
        "k", "x", s=G.x.sum().over(ibis.window(group_by="k", order_by="x", preceding=None))
    ),
    "min over a window": G.select("k", "x", lo=G.x.min().over(group_by="k")),
}


@pytest.fixture(scope="module")
def con():
    c = connect()
    for name, t in TABLES.items():
        put_table(c, name, t)
    return c


def plan_of(con, query: str | ibis.Table) -> str:
    return (
        substrait_json(con, query, semantics="duckdb")
        if isinstance(query, str)
        else to_substrait_json(query)
    )


def canonical(rows: list[tuple]) -> list[tuple]:
    """Decimals at their scale, doubles to the 6 places Lean prints them."""

    def v(x: object) -> object:
        if isinstance(x, D):
            return str(x)
        return round(x, 6) if isinstance(x, float) else x

    return sorted((tuple(v(x) for x in r) for r in rows), key=repr)


def engine_rows(con, plan: str, engine: str) -> list[tuple]:
    out = run_plan(con, written_plan(plan), engine)
    return canonical([tuple(r.values()) for r in out.to_pylist()])


@pytest.mark.parametrize("label", list(CASES))
def test_polars_runs_decimal_plans_as_the_reference(con, label):
    plan = plan_of(con, CASES[label])
    lean = canonical(lean_values(json.dumps(inline_tables(json.loads(plan), ROWS))))
    assert engine_rows(con, plan, "polars") == lean
    assert engine_rows(con, plan, "duckdb") == lean


def test_the_cases_tell_polars_choices_apart():
    """Natively, Polars rounds these halves to even and a product to the
    larger scale (polars-decimal-arith, polars-decimal-casts): the cases
    above would fail without the shims."""
    a = pl.Series([D("12.35"), D("-0.05"), D("0.25")], dtype=pl.Decimal(10, 2))
    assert a.cast(pl.Decimal(10, 1)).to_list() == [D("12.4"), D("-0.0"), D("0.2")]
    assert (a * pl.Series([D("1.5"), D("2.5"), D("-0.5")], dtype=pl.Decimal(5, 1))).to_list() == [
        D("18.52"), D("-0.12"), D("-0.12")
    ]  # fmt: skip
    assert pl.Series([0.625]).cast(pl.Decimal(10, 2)).to_list() == [D("0.62")]
    assert pl.Series([D("0.01"), D("0.00")], dtype=pl.Decimal(10, 2)).mean() == 0.005


@pytest.mark.parametrize(
    ("u", "k", "expected"),
    [(125, 1, 13), (-125, 1, -13), (135, 1, 14), (124, 1, 12), (-5, 1, -1), (4, 1, 0),
     (250, 2, 3), (-250, 2, -3), (10**38 - 1, 38, 1), (-(10**38 - 1), 1, -(10**37))],
)  # fmt: skip
def test_rescale_rounds_half_away_from_zero(u, k, expected):
    s = pl.DataFrame({"u": [u]}, schema={"u": pl.Int128})
    assert s.select(shims.decimal_round_half_away(pl.col("u"), k)).item() == expected


@pytest.mark.parametrize(
    ("x", "n", "k"),
    [(20000, 3, 0), (-20000, 3, 0), (5, 2, 0), (-5, 2, 0), (1, -2, 4), (-1, 32, 4),
     (10**37, 7, 0), (10**33 + 1, 3, 4), (2**63, -(2**63), 18), (123, 2**63 - 1, 18)],
)  # fmt: skip
def test_division_rounds_half_away_from_zero(x, n, k):
    """`roundDivInt? (x · 10ᵏ) n`, without leaving 128 bits on the way."""
    df = pl.DataFrame({"x": [x], "n": [n]}, schema={"x": pl.Int128, "n": pl.Int128})
    q, bad = shims.decimal_div_half_away(pl.col("x"), pl.col("n"), k)
    got, flagged = df.select(q.alias("q"), bad.alias("b")).row(0)
    num, den = abs(x) * 10**k, abs(n)
    expected = (2 * num + den) // (2 * den) * (1 if (x < 0) == (n < 0) else -1)
    assert not flagged
    assert got == expected


def test_a_divided_average_is_the_checkers_quotient() -> None:
    """`DecimalAvg.quotient`, node by node, is `roundDivInt? (x · 10⁴) n`: its divisions are
    never of a product past 128 bits. It raises where `BinFn.dmul`'s entry does, past
    `2¹²⁶ - 1`, or past the declared digits, and an average of up to 33 digits never does."""
    rng = random.Random(5482)
    rows: list[tuple[int | None, int | None]] = [
        (None, 3), (None, 0), (1, None), (7, 0), (5, 2), (-5, 2), (1, 3), (-1, 3), (2, 3),
        (10**38 - 1, 1), (1 - 10**38, 1), (10**38 - 1, 2**63 - 1), (2**126 // 10**4, 1),
        (2**126 // 10**4 + 1, 1),
    ]  # fmt: skip
    counts = (1, 2, 3, 7, 10**6, 2**63 - 1)
    rows += [
        (rng.choice((-1, 1)) * rng.randrange(10 ** rng.randrange(1, 39)), rng.choice(counts))
        for _ in range(5000)
    ]
    df = pl.DataFrame(rows, schema={"x": pl.Int128, "n": pl.Int64}, orient="row")
    total = expr.Val(expr.of_unscaled(pl.col("x"), 2), pl.Decimal(38, 2))
    v = expr.decimal_avg(total, expr.Val(pl.col("n"), pl.Int64), 38, 6)
    flag = pl.any_horizontal(i.flag for i in v.issues)
    for (x, n), (q, raised) in zip(
        rows, df.select(v.expr.to_physical().alias("q"), flag.alias("r")).rows(), strict=True
    ):
        if x is None or not n:
            assert (q, raised) == (None, False), (x, n)
            continue
        size = (2 * abs(x) * 10**4 + n) // (2 * n)
        assert raised == (abs(x) // n * 10**4 >= 2**126 or size >= 10**38), (x, n)
        assert not raised or abs(x) // n >= 10**33
        assert raised or q == (size if x >= 0 else -size), (x, n)


@pytest.mark.parametrize("keys", [[], ["k"]])
def test_only_polars_plans_hold_the_divided_average(keys: list[str]) -> None:
    """Ruling 585 Q4: the plan the checker writes for an engine that selects no kind is
    as before. Polars's holds the quotient once, reads back as itself, and is not divided
    again (`ExactKind.written`)."""
    from sverify._checker import run_checker
    from sverify.engine import engine_plan
    from sverify.sql.core import to_sql
    from sverify.sql.core._base import Unsupported

    g = ibis.table({"k": "int64", "x": "decimal(10,2)"}, name="g")
    plan = written_plan(to_substrait_json(g.aggregate(r=g.x.mean(), by=[g[k] for k in keys])))
    for engine in ("duckdb", "spark"):
        assert "sverify_decimal_avg" not in engine_plan(plan, engine)
    divided = engine_plan(plan, "polars")
    assert divided.count('"sverify_decimal_avg') == 1
    code, again, _ = run_checker(("--write-sorts",), divided)
    assert (code, again) == (0, divided)
    assert engine_plan(divided, "polars").count('"sverify_decimal_avg') == 1
    with pytest.raises(Unsupported, match="sverify_decimal_avg runs on polars only"):
        to_sql(divided, "duckdb")


@pytest.mark.parametrize(
    ("sql", "issue"),
    [
        # 12.35 needs four digits.
        ("SELECT CAST(a AS DECIMAL(3,2)) AS r FROM t", polars_engine.IntegerOverflow),
        ("SELECT CAST(i AS DECIMAL(2,2)) AS r FROM t", polars_engine.IntegerOverflow),
        ("SELECT CAST(f * 1e30 AS DECIMAL(38,10)) AS r FROM t", polars_engine.RuntimeIssue),
        ("SELECT CAST(f / 0.0 AS DECIMAL(10,2)) AS r FROM t", polars_engine.RuntimeIssue),
    ],
)
def test_overflow_raises_where_the_reference_does(con, sql, issue):
    plan = written_plan(plan_of(con, sql))
    with pytest.raises(issue):
        run_plan(con, plan, "polars")


def test_a_product_past_38_digits_raises(con):
    """The product is computed only where it fits the result's precision, so
    its `Int128` never wraps: (10¹⁹ − 1)² at scale 4 has 42 digits."""
    plan = written_plan(plan_of(con, "SELECT x * x AS r FROM w"))
    with pytest.raises(polars_engine.IntegerOverflow, match="multiply leaves DECIMAL"):
        run_plan(con, plan, "polars")


def test_a_double_cast_to_decimal_runs_as_the_reference_on_polars():
    """Polars's native cast rounds the product `x · 10ˢ` half to even (0.125 is
    0.12, polars-decimal-casts), and the reference half away from zero. Polars's
    run path writes the reference's (`double_to_decimal`), so a proved cast gives
    the reference's values. A switch of `UnFn.ftod` to Polars's native cast fails
    here (ruling 278, #2523). 1.005 is a near-tie: its product rounds to
    100.49999999999999, so it gives 1.00 on every route."""
    con = sv.connect()
    con.put("t", pa.table({"f": pa.array([0.125, -0.125, 0.375, 1.005], pa.float64())}))
    t = con.table("t")
    report = sv.verify(t.select(r=t.f.cast("decimal(3, 2)")), requires={"t": [ibis._.f.abs() < 9]})
    assert report.verdict == sv.Verdict.PROVED, str(report)
    out = report.run(con, "polars")
    assert report.routes["polars"].taken == "translated", report.routes["polars"]
    assert out.column("r").to_pylist() == [D("0.13"), D("-0.13"), D("0.38"), D("1.00")]


#: Ruling 278's ties and negatives, zeros of both signs, near-ties and a plain value.
CAST_DOUBLES = [
    0.0, -0.0, 0.125, -0.125, 0.375, -0.375, 0.5, -0.5, 1.5, 2.5, -2.5, 0.625, 1.005, 2.675,
    -2.675, 123.456, -0.004, 1e-9, 99999.99,
]  # fmt: skip


def _double_cast_plan(con, xs, target):
    put_table(con, "r", pa.table({"x": pa.array(xs, pa.float64())}))
    return written_plan(substrait_json(con, f"SELECT CAST(x AS {target}) AS o FROM r", "portable"))


@pytest.mark.parametrize("scale", [0, 1, 2, 3, 9, 18, 22])
def test_the_double_to_decimal_rendering_is_the_references(scale):
    """`UnFn.ftod` is a named rendering on Polars (`double_to_decimal`,
    docs/trusted-base.md): the lowering refuses it, and the run path writes the
    reference's `x · 10ˢ` rounded half away from zero where Polars's own cast
    rounds half to even (polars-decimal-casts)."""
    con = connect()
    plan = _double_cast_plan(con, CAST_DOUBLES, f"DECIMAL(38, {scale})")
    rows = [(x,) for x in CAST_DOUBLES]
    want = lean_values(json.dumps(inline_tables(json.loads(plan), {"r": rows})))
    assert run_plan(con, plan, "polars").column("o").to_pylist() == [r[0] for r in want]


def test_the_double_to_decimal_rendering_refuses_past_scale_22():
    """Past `10²²` the double `10ˢ` is inexact and Polars's product rounds twice."""
    con = connect()
    plan = _double_cast_plan(con, [0.125], "DECIMAL(38, 23)")
    with pytest.raises(polars_engine.Unsupported, match="22 decimal places"):
        run_plan(con, plan, "polars")


@pytest.mark.parametrize(
    ("x", "target", "message"),
    [
        (float("nan"), "DECIMAL(10, 2)", "NaN or infinity"),
        (float("inf"), "DECIMAL(10, 2)", "NaN or infinity"),
        (float("-inf"), "DECIMAL(10, 2)", "NaN or infinity"),
        (1e9, "DECIMAL(5, 2)", "DECIMAL"),  # a product of more than p digits
        (1e30, "DECIMAL(38, 10)", "DECIMAL"),  # a product past 2¹²⁷
        # The product is the double nearest 10ᵖ, which is below it (ruling 546).
        (1e28, "DECIMAL(38, 10)", "DECIMAL"),
        (-1e22, "DECIMAL(23, 1)", "DECIMAL"),
    ],
)
def test_the_double_to_decimal_rendering_raises_where_the_reference_does(x, target, message):
    con = connect()
    with pytest.raises(Exception, match=message):
        run_plan(con, _double_cast_plan(con, [x], target), "polars")


def test_the_double_to_decimal_rendering_ends_at_the_double_nearest_the_power():
    """Ruling 546, amendment A: at each precision the rendering stops at `float(10**p)` and gives
    the last whole double below it."""
    con = connect()
    for p in range(1, 39):
        end = float(10**p)
        below = end - 1 if p < 16 else math.nextafter(end, 0)
        plan = _double_cast_plan(con, [below, -below], f"DECIMAL({p}, 0)")
        assert run_plan(con, plan, "polars").column("o").to_pylist() == [D(below), D(-below)], p
        with pytest.raises(polars_engine.RuntimeIssue):
            run_plan(con, _double_cast_plan(con, [end], f"DECIMAL({p}, 0)"), "polars")


@pytest.mark.parametrize("executor", ["in-memory", "streaming"])
def test_polars_own_double_cast_ends_elsewhere(executor):
    """polars-decimal-casts: Polars's own cast gives a value at 1e28 to `Decimal(38, 10)` and
    raises at 1e38 to `Decimal(38, 0)`; the reference raises at both (ruling 546)."""

    def cast(x: float, scale: int) -> D:
        frame = pl.LazyFrame({"x": [x]}).select(pl.col("x").cast(pl.Decimal(38, scale)))
        return frame.collect(engine=executor).item()

    assert cast(1e28, 10) == D("9999999999999999774880982345.6034029568")
    with pytest.raises(pl.exceptions.InvalidOperationError):
        cast(1e38, 0)


def test_a_decimal_rescale_runs_as_the_reference_on_polars():
    """Polars's native cast of a decimal to a smaller scale rounds half to even
    (0.125 is 0.12, polars-decimal-casts), and the reference half away from zero.
    Polars's run path writes the reference's (`decimal_round_half_away`), so a
    proved rescale gives the reference's values at the ties. A switch of
    `UnFn.dround` to Polars's native cast fails here (ruling 278's addendum,
    #2566)."""
    con = sv.connect()
    con.put(
        "t",
        pa.table(
            {"d": pa.array([D("0.125"), D("-0.125"), D("0.135"), D("0.250")], pa.decimal128(4, 3))}
        ),
    )
    t = con.table("t")
    report = sv.verify(t.select(r=t.d.cast("decimal(4, 2)")))
    assert report.verdict == sv.Verdict.PROVED, str(report)
    out = report.run(con, "polars")
    assert report.routes["polars"].taken == "translated", report.routes["polars"]
    assert out.column("r").to_pylist() == [D("0.13"), D("-0.13"), D("0.14"), D("0.25")]


def test_decimal_add_and_subtract_never_rescale() -> None:
    """Ruling 282's C7 (`Polars/Engine.lean`): Polars's `+` and `-` of decimals give
    `D(38, max(s₁, s₂))`, the reference's scale, exactly, so `decimal_rescale`
    is never exercised there (polars-decimal-arith)."""
    df = pl.DataFrame(
        {
            "a": pl.Series([D("12.35"), D("-0.05")], dtype=pl.Decimal(10, 2)),
            "b": pl.Series([D("1.5"), D("2.5")], dtype=pl.Decimal(5, 1)),
        }
    )
    out = df.lazy().select(s=pl.col.a + pl.col.b, d=pl.col.a - pl.col.b).collect(engine="streaming")
    assert out.schema["s"] == pl.Decimal(38, 2) and out.schema["d"] == pl.Decimal(38, 2)
    assert out["s"].to_list() == [D("13.85"), D("2.45")]
    assert out["d"].to_list() == [D("10.85"), D("-2.55")]


@pytest.fixture
def guard_free_calls(monkeypatch) -> list[str]:
    """The engines `report.run` ran guard-free (`sverify.report.run_guard_free`)."""
    from sverify import report as report_module

    calls: list[str] = []
    real = report_module.run_guard_free

    def spy(con, plan_json, engine, *args, **kwargs):
        calls.append(engine)
        return real(con, plan_json, engine, *args, **kwargs)

    monkeypatch.setattr(report_module, "run_guard_free", spy)
    return calls


def _decimal_report(query, verdict=sv.Verdict.PROVED):
    con = sv.connect()
    con.put(
        "t",
        pa.table(
            {
                "a": pa.array([D("12.35"), D("-0.05"), None], pa.decimal128(10, 2)),
                "b": pa.array([D("1.5"), D("2.5"), D("-3.5")], pa.decimal128(5, 1)),
            }
        ),
    )
    report = sv.verify(query(con.table("t")))
    assert report.verdict == verdict, str(report)
    assert report._guard_free, str(report)
    return report, con


def test_a_decimal_product_keeps_its_guards_on_polars(guard_free_calls) -> None:
    """Ruling 282 Q5: `dmul`'s entry is one-sided, so a plan with a decimal
    multiply is not `ExactOnB` on Polars (`exact_lowering`) and runs with its
    guards there, guard-free elsewhere."""
    report, con = _decimal_report(lambda t: t.select(r=t.a * t.b))
    assert report._exact_lowering is not None
    assert report._exact_lowering.get("polars") is False
    out = report.run(con, "polars")
    assert report.routes["polars"].taken == "translated", report.routes["polars"]
    assert out.column("r").to_pylist() == [D("18.525"), D("-0.125"), None]
    assert "polars" not in guard_free_calls


def test_a_plan_without_a_decimal_product_runs_guard_free_on_polars(guard_free_calls) -> None:
    """Ruling 282 Q5: every other entry is exact, so a guard-free plan without
    `dmul` runs guard-free on Polars (`Rel.polars_sound`). The sum is of one
    scale: a sum of two scales brings one to the other by a `dmul` by `10ᵏ`."""
    report, con = _decimal_report(lambda t: t.select(r=t.a + t.a))
    assert report._exact_lowering is not None
    assert report._exact_lowering.get("polars", True) is True
    out = report.run(con, "polars")
    assert report.routes["polars"].taken == "translated", report.routes["polars"]
    assert out.column("r").to_pylist() == [D("24.70"), D("-0.10"), None]
    assert guard_free_calls == ["polars"]


def test_a_decimal_avg_runs_guard_free_on_polars(guard_free_calls) -> None:
    """A decimal `AVG` is `SUM · 10⁴ ÷ COUNT` in the plan, a product no bound on a
    column covers. Polars divides first, as the plan its table lowers does
    (`DecimalAvg.divideFirst`, `Rel.polars_sound_divided`), so it runs guard-free. The
    `SUM`'s overflow stays a run-time check."""
    report, con = _decimal_report(
        lambda t: t.aggregate(m=t.a.mean(), n=t.a.count()), sv.Verdict.PROVED_WITH_CHECKS
    )
    assert report._exact_lowering is not None
    assert report._exact_lowering.get("polars") is True
    out = report.run(con, "polars")
    assert report.routes["polars"].taken == "translated", report.routes["polars"]
    assert out.to_pylist() == [{"m": D("6.150000"), "n": 2}]
    assert guard_free_calls == ["polars"]


def test_without_exact_lowering_polars_keeps_its_guards(guard_free_calls) -> None:
    """The gate fails closed: a report whose checker wrote no `exact_lowering`
    (an older one) runs with its guards on Polars, even for a plan without
    `dmul`."""
    report, con = _decimal_report(lambda t: t.select(r=t.a + t.a))
    report._exact_lowering = report._run_exact_lowering = None
    out = report.run(con, "polars")
    assert out.column("r").to_pylist() == [D("24.70"), D("-0.10"), None]
    assert guard_free_calls == []


def test_a_product_past_2_127_raises_an_overflow() -> None:
    """Ruling 282 Q5: unscaled values whose product passes `2¹²⁷` (here
    `(10³⁸ − 1)²`) raise an overflow on Polars, before its Int128 `*` wraps."""
    big = pa.table({"x": pa.array([D("9" * 38)], pa.decimal128(38, 0))})
    c = connect()
    put_table(c, "z", big)
    plan = written_plan(plan_of(c, "SELECT x * x AS r FROM z"))
    with pytest.raises(polars_engine.IntegerOverflow, match="multiply leaves DECIMAL"):
        run_plan(c, plan, "polars")


def test_an_inlined_decimal_past_28_digits_keeps_every_digit_on_polars() -> None:
    """A decimal literal of the plan, here an input inlined as its rows, was
    rounded to Python's default 28 digits, and one of 38 digits came out NULL
    (#2673)."""
    big = D("-9999999999999999999999999999.9999999999")
    c = connect()
    put_table(c, "z", pa.table({"x": pa.array([big, None], pa.decimal128(38, 10))}))
    inlined = inline_tables(
        json.loads(plan_of(c, "SELECT x, -x AS y FROM z")), {"z": [(big,), (None,)]}
    )
    out = run_plan(c, written_plan(json.dumps(inlined)), "polars")
    assert out.to_pylist() == [{"x": big, "y": big.copy_negate()}, {"x": None, "y": None}]


#: The longest line of tpch-q01's Polars plan (`LazyFrame.explain`), 2,808 characters
#: with each product's operands bound (#2801); 384,642 before, past the 65,535 that
#: Polars's plan formatter takes (PL-20).
Q01_LINE_MAX = 8_000


@needs_repo
def test_nested_decimal_products_stay_inspectable() -> None:
    """A product of products reads each operand as a column of its own
    (`Exprs.bind`), so tpch-q01's `SUM(price * (1 - discount) * (1 + tax))`
    stays linear in size: Polars describes its streaming plan, and
    `fallback_nodes` finds no fallback (#2801)."""
    from sverify_dev import catalogue

    schemas = catalogue.load_schemas()
    q = next(q for q in catalogue.load_queries() if q.id == "tpch-q01")
    plan = written_plan(to_substrait_json(catalogue.build(q, schemas, "native")))
    tables = catalogue.synthetic(schemas, q.dataset, "native", rows=4)
    lf, _ = polars_engine._translate(plan, tables)
    assert max(map(len, lf.explain().splitlines())) < Q01_LINE_MAX
    assert polars_engine.fallback_nodes(lf) == []
