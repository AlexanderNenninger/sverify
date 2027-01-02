"""The types the Ibis producer computes mixed operands in are the ones Ibis's
DuckDB SQL computes them in (D74): Lean's rows of the plan are DuckDB's rows
of Ibis's SQL, or both raise. Where Ibis's type of the result and its SQL's
value part, the producer refuses."""

import datetime as dt
import json
from decimal import Decimal as D

import ibis
import ibis.selectors as s
import pytest

import sverify as sv
from sverify._lean_eval import LeanRaised, inline_tables, lean_values
from sverify.engine import connect
from sverify.ibis_substrait import Unsupported, to_substrait
from sverify.testing import duckdb_ibis

pytestmark = pytest.mark.backend("duckdb")

NOON = dt.datetime(2026, 1, 1, 12)
INTS = ibis.table({"a": "int64"}, name="t")
TEMPORAL = ibis.table({"ts": "timestamp", "d": "date"}, name="t")
NUMBERS = ibis.table({"d": "decimal(5,2)", "f": "float64", "g": "float32"}, name="t")
DECIMALS = ibis.table({"a": "decimal(5,1)", "b": "decimal(6,2)"}, name="t")
SCALES = ibis.table({"a": "decimal(5,2)", "b": "decimal(6,1)"}, name="t")
STAMPS = ibis.table({"xs": "array<timestamp>"}, name="t")

#: (issue, table, its one row, expression)
CASES = [
    ("#4340", TEMPORAL, (NOON, NOON.date()), lambda t: t.select(r=t.ts == t.d)),
    ("#4340", TEMPORAL, (NOON, NOON.date()), lambda t: t.select(r=t.d == t.ts)),
    ("#4340", TEMPORAL, (NOON, NOON.date()), lambda t: t.select(r=t.ts.between(t.d, t.d))),
    ("#4341", NUMBERS, (D("1.00"), 1.004, 1.0), lambda t: t.select(r=t.d == t.f)),
    ("#4341", NUMBERS, (D("1.00"), 1.004, 1.0), lambda t: t.select(r=t.f == t.d)),
    ("#4343", DECIMALS, (D("1.0"), D("1.04")), lambda t: t.select(r=t.a.nullif(t.b))),
    ("#4343", DECIMALS, (D("1.0"), D("1.00")), lambda t: t.select(r=t.a.nullif(t.b))),
    # #4344: a bound of the column's scale or less is rescaled exactly, to
    # the column's exact scale, not Ibis's.
    (
        "#4344",
        DECIMALS,
        (D("2.0"), D("1.94")),
        lambda t: t.select(r=(t.a * t.a).clip(upper=t.b) > 1.9),
    ),
    ("#4344", SCALES, (D("1.00"), D("2.0")), lambda t: t.select(r=t.a.clip(upper=t.a + t.a))),
    ("#4344", SCALES, (D("1.00"), D("2.0")), lambda t: t.select(r=t.a.clip(lower=t.b))),
    # #6747: Ibis types a decimal plus a double a decimal, and its SQL's value is a double.
    *(
        ("#6747", NUMBERS, (d, f, 1.0), use)
        for d, f in ((D("1.25"), 0.1), (D("-3.10"), 0.5), (None, 1.0), (D("9.00"), None))
        for use in (
            lambda t: t.select(r=(t.d + t.f).clip(lower=0, upper=t.f) + 1),
            lambda t: t.select(r=(t.d * t.f).clip(upper=0.5) / 2 > 0.1),
            lambda t: t.agg(r=(t.f + t.d).clip(lower=0).sum()),
        )
    ),
    # #6753: Ibis's SQL casts a rounded double to the decimal of Ibis's type.
    *(
        ("#6753", NUMBERS, (d, f, 1.0), use)
        for d, f in ((D("0.05"), 0.05), (D("-3.10"), 0.6), (None, 1.0), (D("999.00"), 0.996))
        for use in (
            lambda t: t.filter((t.d + t.f).round(2) * 3 * 10 == 3),
            lambda t: t.select(r=(t.d + t.f).round(2) * 3),
            lambda t: t.select(r=(t.d + t.f).floor() + t.d),
            lambda t: t.select(r=(t.d * t.f).ceil() * 3),
            lambda t: t.select(r=t.d.abs().sqrt().round(2) * 3),
            lambda t: t.agg(r=(t.d + t.f).sum().round(2)),
            lambda t: t.agg(r=(t.d + t.f).mean().floor()),
            lambda t: t.select(r=(t.d + t.f).cast("!decimal(5, 2)") * 3),
            lambda t: t.mutate(p=t.d + t.f).pivot_longer("p").select(r=ibis._.value * 3),
            lambda t: t.agg(r=(t.d * t.d).collect()[0].cast("!decimal(5, 2)")),
        )
    ),
    ("#4340", STAMPS, ([NOON.replace(hour=0)],), lambda t: t.select(r=t.xs.contains(NOON.date()))),
]


def _rows(t: ibis.Table, row: tuple, expr: ibis.Table) -> tuple[object, object]:
    con = connect()
    con.create("t", t.schema(), [row])
    try:
        out = duckdb_ibis(con, expr)
        duck: object = list(zip(*(c.to_pylist() for c in out.columns), strict=True))
    except Exception:  # noqa: BLE001 - an overflow DuckDB raises
        duck = "raises"
    plan = inline_tables(to_substrait(expr), {"t": [dict(zip(t.columns, row, strict=True))]})
    try:
        lean: object = lean_values(json.dumps(plan))
    except LeanRaised:
        lean = "raises"
    return lean, duck


@pytest.mark.parametrize(("issue", "t", "row", "build"), CASES)
def test_mixed_operands_compute_as_ibiss_sql_does(issue, t, row, build):
    lean, duck = _rows(t, row, build(t))
    assert lean == duck, issue


@pytest.mark.parametrize(
    ("build", "message"),
    [
        # #4340: a date to Ibis, the timestamp to its SQL.
        (lambda t: t.select(r=ibis.ifelse(t.ts.hour() > 0, t.ts, t.d)), "a date and a timestamp"),
        # `NULLIF(a, b)` is `a` to the SQL; Ibis types it by precedence.
        (lambda t: t.select(r=t.d.nullif(t.ts)), "a date and a timestamp"),
        # #4341: DuckDB compares at FLOAT, which the model holds no decimal cast to (#4440).
        (lambda t: NUMBERS.select(r=NUMBERS.g == NUMBERS.d), "float32"),
        (lambda t: t.select(r=t.ts.nullif(t.d)), "a date and a timestamp"),
        # #6753: a decimal to Ibis, a double to its SQL, as is each element.
        (
            lambda t: NUMBERS.agg(r=(NUMBERS.d + NUMBERS.f).collect()),
            r'doubles .*cast\("float64"\)',
        ),
        (
            lambda t: NUMBERS.agg(z=(NUMBERS.d + NUMBERS.f).collect()).select(r=ibis._.z.length()),
            "doubles and Ibis types decimals",
        ),
        (lambda t: NUMBERS.select(r=ibis.array([NUMBERS.d * NUMBERS.f])), "Ibis types decimals"),
        (lambda t: NUMBERS.agg(r=NUMBERS.d.sqrt().collect()), "Ibis types decimals"),
        # #4344: Ibis types the result an integer, its SQL a decimal.
        (lambda t: INTS.select(r=INTS.a.clip(upper=1.9)), "clip"),
    ],
)
def test_types_ibis_and_its_sql_part_on_are_refused(build, message):
    with pytest.raises(Unsupported, match=message):
        to_substrait(build(TEMPORAL))


PIVOTS = {
    "d * d": lambda t: t.d * t.d,
    "d * e": lambda t: t.d * t.e,
    "d + e": lambda t: t.d + t.e,
    "d * i": lambda t: t.d * t.i,
    "d * 0.125": lambda t: t.d * D("0.125"),
    "d": lambda t: t.d,
}


@pytest.mark.backend("duckdb", "polars", "spark")
@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("value", PIVOTS)
def test_pivot_longer_rounds_a_product_as_ibiss_sql_does(engine, value, target):
    """#6782: Ibis's SQL casts the values to the type it states for the column. The cast can't
    overflow in the plan, so the report stays proved."""
    t = ibis.table({"i": "int32", "d": "decimal(5, 2)", "e": "decimal(9, 4)"}, name="t")
    rows = [(1, D("1.25"), D("0.5000")), (2, D("-3.10"), D("1.1111")), (3, D("0.05"), None)]
    rows += [(4, None, D("2.0000")), (None, D("1.15"), D("0.0005"))]
    long = t.select("i", v=PIVOTS[value](t), d=t.d).pivot_longer(s.cols("v", "d"))
    con = connect("duckdb" if engine == "spark" else engine)
    duck = connect()
    limit = ibis.literal(D("1.56"), "decimal(5, 2)")
    for q in (long, long.filter(ibis._.value > limit)):
        report = sv.verify(q)
        assert report.verdict == "proved"
        for data in ([], rows):
            for c in (con, duck):
                c.create("t", t.schema(), data)
            got, want = report.run(con, target).to_pylist(), duckdb_ibis(duck, q).to_pylist()
            assert sorted(map(_values, got)) == sorted(map(_values, want))


def _values(row):
    return str((row["i"], row["name"], None if row["value"] is None else float(row["value"])))


@pytest.mark.backend("duckdb", "polars", "spark")
@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("empty", [False, True])
def test_a_rounded_sum_of_a_decimal_and_a_double_is_ibiss_decimal(engine, empty, target):
    """#6753: a filter on it kept other rows than Ibis's. Every engine gives DuckDB's cast."""
    t = ibis.table({"i": "int64", "d": "decimal(18, 2)", "f": "float64"}, name="t")
    small = [
        (D("0.05"), 0.05),
        (D("1.05"), 0.05),
        (D("-3.10"), 0.6),
        (None, 0.5),
        (D("2.00"), None),
    ]
    # Doubles that hold no multiple of 0.01: the cast rounds their product with 100.
    wide = [(D(0), 6389415913011519.0), (D(0), 96326925205158.1), (D("0.00"), -0.0)]
    v = t.d + t.f
    for q, rows in (
        (t.filter(v.round(2) * 3 * 10 == 3).select("i"), small),
        (t.select("i", r=v.round(2), l=v.floor(), c=v.ceil()), small + wide),
    ):
        data = [] if empty else [(i, *row) for i, row in enumerate(rows)]
        con = connect("duckdb" if engine == "spark" else engine)
        duck = connect()
        for c in (con, duck):
            c.create("t", t.schema(), data)
        got = sv.verify(q).run(con, target, unverified=True).to_pylist()
        want = duckdb_ibis(duck, q).to_pylist()
        assert sorted(got, key=lambda r: r["i"]) == sorted(want, key=lambda r: r["i"])
