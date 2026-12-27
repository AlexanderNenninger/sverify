"""DECIMAL in the reference model (#27): a decimal is its unscaled integer.

The expected values follow the reference's rules (decided on #27, from how
DuckDB, Polars, Spark and DataFusion compute decimals): `+`, `-` and `×` are
exact; a smaller scale rounds half away from zero; to an integer truncates
toward zero; `AVG` is a `DECIMAL(p + 4, s + 4)` rounded half away from zero;
a double becomes `round(x · 10ˢ)` computed in doubles. The lift writes the
plans of the SQL here.
"""

import json
from decimal import Context
from decimal import Decimal as D

import duckdb
import ibis
import pyarrow as pa
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from sverify._lean_eval import LeanRaised, inline_tables, lean_values
from sverify.engine import connect, put_table, run_checker, run_plan, substrait_json, written_plan
from sverify.ibis_substrait import to_substrait_json

TABLES = {
    "t": pa.table(
        {
            "a": pa.array([D("12.35"), D("-0.05"), D("-12.35"), None], pa.decimal128(10, 2)),
            "b": pa.array([D("1.5"), D("2.5"), D("-3.5"), D("3.0")], pa.decimal128(5, 1)),
            "i": pa.array([3, -7, 2, 0], pa.int64()),
            "f": pa.array([0.125, -2.675, 0.145, 2.5], pa.float64()),
        }
    ),
    "g": pa.table(
        {
            "k": pa.array([1, 1, 1, 2, 2, 3], pa.int64()),
            "x": pa.array(
                [D("0.01"), D("0.01"), D("0.00"), D("-0.05"), None, None], pa.decimal128(10, 2)
            ),
        }
    ),
}
ROWS = {name: [tuple(r.values()) for r in t.to_pylist()] for name, t in TABLES.items()}
SCHEMAS = {
    "t": {"a": "decimal(10,2)", "b": "decimal(5,1)", "i": "int64", "f": "float64"},
    "g": {"k": "int64", "x": "decimal(10,2)"},
}


#: The tables in Ibis, for what the SQL lift does not read: `avg` of a
#: decimal (DuckDB's is a double; the model's a decimal at scale + 4) and
#: casts that round in DuckDB but truncate in the reference.
T = ibis.table(SCHEMAS["t"], name="t")
G = ibis.table(SCHEMAS["g"], name="g")


@pytest.fixture(scope="module")
def con():
    c = connect()
    for name, t in TABLES.items():
        put_table(c, name, t)
    return c


def lean(con, query: str | ibis.Table) -> list[tuple]:
    """`Rel.eval`'s rows, decimals as `Decimal`s printed at their scale."""
    plan = json.loads(
        substrait_json(con, query, semantics="duckdb")
        if isinstance(query, str)
        else to_substrait_json(query)
    )
    rows = lean_values(json.dumps(inline_tables(plan, ROWS)))
    return [tuple(str(v) if isinstance(v, D) else v for v in r) for r in rows]


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        # Exact, at the larger scale (`+`, `-`) and the sum of the scales (`×`).
        ("SELECT a + b AS r FROM t", ["13.85", "2.45", "-15.85", None]),
        ("SELECT a - b AS r FROM t", ["10.85", "-2.55", "-8.85", None]),
        ("SELECT a * b AS r FROM t", ["18.525", "-0.125", "43.225", None]),
        ("SELECT a * i AS r FROM t", ["37.05", "0.35", "-24.70", None]),
        ("SELECT -a AS r FROM t", ["-12.35", "0.05", "12.35", None]),
        (T.select(r=T.a.abs()), ["12.35", "0.05", "12.35", None]),
        # Compared at one scale.
        ("SELECT a > b AS r FROM t", [True, False, False, None]),
        ("SELECT a = CAST('12.35' AS DECIMAL(10,2)) AS r FROM t", [True, False, False, None]),
        # A smaller scale rounds half away from zero; an integer truncates.
        (T.select(r=T.a.cast("decimal(10, 1)")), ["12.4", "-0.1", "-12.4", None]),
        (T.select(r=T.a.cast("int64")), [12, 0, -12, None]),
        ("SELECT CAST(i AS DECIMAL(10,2)) AS r FROM t", ["3.00", "-7.00", "2.00", "0.00"]),
        ("SELECT CAST(a AS DOUBLE) AS r FROM t", [12.35, -0.05, -12.35, None]),
        # `round(x · 10ˢ)` in doubles: -2.675 · 100 is -267.5 there, 0.145 · 100
        # just below 14.5.
        ("SELECT CAST(f AS DECIMAL(10,2)) AS r FROM t", ["0.13", "-2.68", "0.14", "2.50"]),
    ],
)
def test_values(con, sql, expected):
    assert [r[0] for r in lean(con, sql)] == expected


def test_sum_min_max(con):
    assert lean(con, "SELECT sum(a) AS s, min(a) AS lo, max(b) AS hi FROM t") == [
        ("-0.05", "-12.35", "3.0")
    ]


def test_avg_rounds_half_away_from_zero(con):
    """`DECIMAL(10, 2)` averages are `DECIMAL(14, 6)`: 0.02 / 3 is 0.006667."""
    by_k = G.group_by("k").aggregate(v=G.x.mean(), s=G.x.sum(), n=G.x.count()).order_by("k")
    assert lean(con, by_k) == [
        (1, "0.006667", "0.02", 3),
        (2, "-0.050000", "-0.05", 1),
        (3, None, None, 0),
    ]
    assert lean(con, G.aggregate(v=G.x.mean())) == [("-0.007500",)]


def test_duckdb_sql_averages_a_decimal_as_a_double(con):
    """DuckDB types the `AVG` of a DECIMAL as a DOUBLE: the exact sum, as a
    double, by the count; NULL without values."""
    sql = "SELECT k, avg(x) AS v, sum(x) AS s, count(x) AS n FROM g GROUP BY k ORDER BY k"
    assert lean(con, sql) == [
        (1, 0.006667, "0.02", 3),
        (2, -0.05, "-0.05", 1),
        (3, None, None, 0),
    ]
    assert lean(con, "SELECT avg(x) AS v FROM g") == [(-0.0075,)]


def test_avg_over_a_window(con):
    """Over a window too: the frame's `SUM` by its `COUNT`, at scale 6."""
    windowed = G.select("k", v=G.x.mean().over(group_by="k")).order_by("k")
    assert lean(con, windowed) == [
        (1, "0.006667"),
        (1, "0.006667"),
        (1, "0.006667"),
        (2, "-0.050000"),
        (2, "-0.050000"),
        (3, None),
    ]


def test_lean_values_raises_where_the_reference_raises(con):
    """`Rel.eval` goes on with a value where a cast does not fit; `lean_values`
    raises as the reference does (`--raises`), and gives the rows where it fits.
    A filter and an aggregate raise too, where a projection is not alone."""
    with pytest.raises(LeanRaised, match="overflow"):
        lean(con, "SELECT CAST(a AS DECIMAL(3, 2)) AS r FROM t")
    assert lean(con, "SELECT CAST(a AS DECIMAL(4, 2)) AS r FROM t")[0] == ("12.35",)
    with pytest.raises(LeanRaised, match="overflow"):
        lean(con, "SELECT a FROM t WHERE CAST(a AS DECIMAL(3, 2)) > 0")
    with pytest.raises(LeanRaised, match="overflow"):
        lean(con, "SELECT sum(CAST(a AS DECIMAL(3, 2))) AS r FROM t")
    # A join condition, with and without an equi-join key (the pairs `evalFast` tests).
    with pytest.raises(LeanRaised, match="overflow"):
        lean(con, "SELECT x.i FROM t x JOIN t y ON CAST(x.a AS DECIMAL(3, 2)) > y.b")
    with pytest.raises(LeanRaised, match="overflow"):
        lean(con, "SELECT x.i FROM t x JOIN t y ON x.i = y.i AND CAST(x.a AS DECIMAL(3, 2)) > 0")
    # Known gap: the overflowing x row has no key match, so its pair is not tested
    # and the raise is missed (the reference evaluates `on` on every pair, D19).
    # A full check would flip this on purpose.
    no_match = "SELECT x.i FROM t x JOIN t y ON x.i = y.i + 100 AND CAST(x.a AS DECIMAL(3, 2)) > 0"
    assert lean(con, no_match) == []
    assert len(lean(con, "SELECT sum(CAST(a AS DECIMAL(4, 2))) AS r FROM t")) == 1
    # A window's aggregate: `12.35` overflows DECIMAL(3, 2). The lift computes the cast in a
    # projection under the window, so this raises there; that a row no frame holds raises
    # nothing is a `#guard` of `windowRaised` (`SubstraitCheck.lean`).
    over = "SELECT sum(CAST(a AS DECIMAL(3, 2))) OVER ({}) AS r FROM t"
    with pytest.raises(LeanRaised, match="overflow"):
        lean(con, over.format("PARTITION BY i"))


@pytest.mark.parametrize(
    ("sql", "errors"),
    [
        # A column holds at most its precision's digits, so these fit.
        ("SELECT a + b AS r FROM t", []),
        ("SELECT CAST(a AS DECIMAL(20,4)) AS r FROM t", []),
        (T.select(r=T.a.cast("int64")), []),
        # A group's sum may leave the 20 digits of its type (#316).
        (G.group_by("k").aggregate(v=G.x.mean()), ["SUM overflow"]),
        # These may not. DuckDB types a product of two decimals of up to 18
        # digits as DECIMAL(18, s), and raises past 18 digits.
        ("SELECT a * b * a AS r FROM t", ["overflow"]),
        ("SELECT CAST(a AS DECIMAL(4,2)) AS r FROM t", ["overflow"]),
        ("SELECT CAST(f AS DECIMAL(10,2)) AS r FROM t", ["cast out of range"]),
        # Within bounds whose casts fit, the cast of a double is safe (#223).
        ("SELECT CAST(f AS DECIMAL(10,2)) AS r FROM t WHERE f BETWEEN 0 AND 100", []),
        (
            "SELECT CAST(f AS DECIMAL(4,2)) AS r FROM t WHERE f BETWEEN 0 AND 100",
            ["cast out of range"],
        ),
    ],
)
def test_verify_reports_overflow_where_it_can_happen(sql, errors):
    report = (
        sv.verify(sql, tables=SCHEMAS, on_inferred="off")
        if isinstance(sql, str)
        else sv.verify(sql, on_inferred="off")
    )
    assert [i.kind for i in report.errors] == errors


def test_casts_keep_bounds():
    """A decimal cast to a double, and back, keeps its bounds."""
    q = T.filter([T.a >= 0, T.a <= 50]).select(d=T.a.cast("float64"))
    report = sv.verify(q, ensures=[_.d >= 0, _.d <= 50])
    assert report.verdict == sv.Verdict.PROVED, str(report)
    q = T.filter([T.f >= 0, T.f <= 100]).select(r=T.f.cast("decimal(10, 2)"))
    report = sv.verify(q, ensures=[_.r >= 0, _.r <= 100])
    assert report.verdict == sv.Verdict.PROVED and report.errors == [], str(report)


def test_decimal_sum_does_not_wrap():
    """Engines add decimals in 128 bits, unlike `BIGINT`s: a sum fits its
    type's 20 digits unless a group is huge, which the job checks."""
    report = sv.verify("SELECT sum(a) AS s FROM t", tables=SCHEMAS)
    assert report.issues == []
    assert [i.kind for i in report.assumed] == ["SUM overflow"]
    assert "fits DECIMAL(20, 2) in every group" in str(report)


#: DuckDB's `test/sql/aggregate/aggregates/test_sum_decimal_overflow.test`
#: (#316): each column's sum leaves 38 digits.
OVERFLOW_ROWS = pa.table(
    {
        "i": pa.array([1, 2], pa.int64()),
        "d": pa.array([D("9" * 38), D(1)], pa.decimal128(38, 0)),
        "d4": pa.array([D("9" * 34 + ".9999"), D("0.0001")], pa.decimal128(38, 4)),
    }
)
OVERFLOW_SCHEMAS = {"decimals": {"i": "int64", "d": "decimal(38,0)", "d4": "decimal(38,4)"}}


@pytest.mark.parametrize(("col", "scale"), [("d", 0), ("d4", 4)])
def test_a_decimal_sum_that_leaves_38_digits_is_reported(col, scale):
    """DuckDB raises "Overflow in SUM of DECIMAL", while `Rel.eval` gives the
    39-digit sum: `verify` reports the overflow, which `infer` assumes away
    and the job checks on the data (#316)."""
    con = duckdb.connect()
    con.register("decimals", OVERFLOW_ROWS)
    sql = f"SELECT sum({col}) AS s FROM decimals"
    with pytest.raises(duckdb.Error, match="Overflow in SUM of DECIMAL"):
        con.execute(sql).fetchall()
    strict = sv.verify(sql, tables=OVERFLOW_SCHEMAS, on_inferred="off")
    assert [i.kind for i in strict.errors] == ["SUM overflow"]
    assert strict.verdict == sv.Verdict.UNPROVED
    report = sv.verify(sql, tables=OVERFLOW_SCHEMAS)
    assert report.verdict == sv.Verdict.PROVED_WITH_CHECKS and report.errors == []
    assert [i.kind for i in report.assumed] == ["SUM overflow"]
    assert f"fits DECIMAL(38, {scale}) in every group" in str(report)


def test_a_bounded_decimal_sum_over_capped_rows_is_proved_to_fit():
    """The row caps and the column's range bound the sum (`Measure.sumFits`)."""
    t = ibis.table({"d": "decimal(20,0)"}, name="t")
    q = t.aggregate(s=t.d.sum())
    capped = sv.verify(
        q, requires={"t": [_.d.between(-(10**18), 10**18), sv.max_rows(1000)]}, on_inferred="off"
    )
    assert capped.errors == [] and capped.assumed == [], str(capped)
    uncapped = sv.verify(q, requires={"t": [_.d.between(-(10**18), 10**18)]}, on_inferred="off")
    assert [i.kind for i in uncapped.errors] == ["SUM overflow"]


def test_decimal_plans_are_written(con):
    """Stage 2: decimal plans are written back as typed calls and casts for
    the engines."""
    plan = substrait_json(con, "SELECT a + b AS r FROM t", semantics="duckdb")
    code, out, _ = run_checker(("--write",), plan)
    assert code == 0 and "decimal" in out


def test_abs_of_a_double_next_to_decimals_is_written(con):
    """A plan with decimals is written only if it reads back the same; `ABS`
    and negation of a double are written as `abs` and `negate` (q89)."""
    t = ibis.table(SCHEMAS["t"], name="t")
    expr = t.select(s=t.a + t.a, g=(t.f - 1.0).abs(), n=-(t.f - 1.0))
    written = written_plan(to_substrait_json(expr))
    got = [tuple(r.values()) for r in run_plan(con, written, "duckdb").to_pylist()]
    fs = [r[3] for r in ROWS["t"]]
    assert sorted(g for _, g, _ in got) == sorted(abs(f - 1.0) for f in fs)
    assert sorted(n for _, _, n in got) == sorted(-(f - 1.0) for f in fs)


def test_a_not_in_subquery_next_to_decimals_is_written(con):
    """A plan with decimals is written only if it reads back the same. A NOT IN
    subquery's CASE used to grow on every reading (#238, TPC-H Q16)."""
    u = ibis.table({"i": "int64"}, name="u")
    t = ibis.table(SCHEMAS["t"], name="t")
    expr = t.filter(~t.i.isin(u.i)).select("i", s=t.a + t.a)
    plan = to_substrait_json(expr)
    written = written_plan(plan)
    assert written_plan(written) == written_plan(written_plan(written))
    put_table(con, "u", pa.table({"i": pa.array([3], pa.int64())}))
    got = sorted(r["i"] for r in run_plan(con, written, "duckdb").to_pylist())
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {**ROWS, "u": [(3,)]})))
    assert got == sorted(r[0] for r in lean) == [-7, 0, 2]


def test_report_shows_decimals_at_their_scale():
    """A decimal's bound is shown in its digits, with its type, not as its
    unscaled integer (#250, TPC-H Q6's `revenue`)."""
    li = ibis.table({"p": "decimal(15,2)", "d": "decimal(15,2)"}, name="lineitem")
    sql = "SELECT sum(p * d) AS revenue FROM lineitem WHERE p >= 900 AND d >= 0.05"
    report = sv.verify(sv.sql(sql, dialect="duckdb", tables={"lineitem": li}), on_inferred="off")
    assert str(report.facts["revenue"]) == "a decimal(28, 4) ≥ 45.0000 or NULL"
    assert "revenue: a decimal(28, 4) ≥ 45.0000 or NULL" in str(report)
    t = ibis.table({"a": "decimal(10,2)"}, name="t")
    # Ibis types `a + a` at `a`'s precision; the model's exact sum needs one more.
    assert str(sv.verify(t.select(b=t.a + t.a)).facts["b"]) == (
        "a decimal(11, 2) in [-199999999.98, 199999999.98] or NULL"
    )


# -- #1497, #1498: a decimal never reaches a width DuckDB cannot hold ----------------


def _run_duckdb(rows: dict, expr, requires=None, **kw):
    """`verify` of the expression on the table `t`, run on DuckDB (no `unverified`)."""
    c = sv.connect()
    c.put("t", pa.table(rows))
    t = c.table("t")
    report = sv.verify(expr(t), requires=requires or {}, **kw)
    return report, report.run(c, "duckdb")


BIG = D(10**37 - 1)


@pytest.mark.parametrize(
    ("make", "expected"),
    [
        (lambda t: t.select(c=t.a > t.b), [True]),
        (lambda t: t.select(c=t.a == t.b), [False]),
        (lambda t: t.select(c=t.a < t.b), [False]),
        (lambda t: t.select(c=t.b < t.a), [True]),
        (lambda t: t.filter(t.a > t.b).select("a").select(c=_.a == _.a), [True]),
    ],
)
def test_comparing_decimals_of_other_scales_does_not_overflow_duckdb(make, expected):
    """DuckDB's own comparison casts both sides to one `DECIMAL(38, s)` and raises on
    a value that does not fit (#1498); the writer compares the integers instead."""
    rows = {
        "a": pa.array([BIG], pa.decimal128(38, 0)),
        "b": pa.array([D("1.5")], pa.decimal128(38, 10)),
    }
    report, out = _run_duckdb(rows, make)
    assert report.verdict == sv.Verdict.PROVED, str(report)
    assert out.column(0).to_pylist() == expected


@pytest.mark.parametrize("sign", [1, -1])
def test_decimal_comparison_across_scales_at_the_boundary(sign):
    """The scale gap's floor and remainder: equal, just below and above, both signs."""
    pairs = [("5", "5.00"), ("5", "5.01"), ("5", "4.99"), ("-5", "-5.00"), ("-5", "-4.99")]
    rows = {
        "a": pa.array([D(a) * sign for a, _ in pairs], pa.decimal128(10, 0)),
        "b": pa.array([D(b) * sign for _, b in pairs], pa.decimal128(10, 2)),
    }
    c = sv.connect()
    c.put("t", pa.table(rows))
    t = c.table("t")
    got = sv.verify(t.select(lt=t.a < t.b, eq=t.a == t.b, gt=t.a > t.b)).run(c, "duckdb")
    want = [
        (D(a) * sign < D(b) * sign, D(a) * sign == D(b) * sign, D(a) * sign > D(b) * sign)
        for a, b in pairs
    ]
    assert [tuple(r.values()) for r in got.to_pylist()] == want


#: Integers and decimals of three scales, each NULL in some row, for the
#: comparisons across scales with a NULL operand (#2664).
_NULLS = pa.table(
    {
        "i": pa.array([1, 2, None, 3, None, -2], pa.int64()),
        "n": pa.array([1, 2, None, None, 3, -2], pa.int32()),
        "d1": pa.array([D("1.5"), D("2.0"), D("2.5"), None, None, D("-1.5")], pa.decimal128(10, 1)),
        "d3": pa.array(
            [D("1.500"), D("2.001"), None, D("3.000"), None, D("-1.501")], pa.decimal128(18, 3)
        ),
    }
)


@pytest.mark.parametrize("op", ["=", "<>", "<", "<=", ">", ">="])
@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("i", "d1"),
        ("d1", "i"),
        ("n", "d3"),
        ("d1", "d3"),
        ("d3", "d1"),
        ("i", "1.5"),
        ("2.25", "n"),
    ],
)
def test_a_comparison_across_scales_with_a_null_operand_is_null(op, a, b):
    """The writer compares across scales as integers, `L = ⌊H/m⌋ AND H mod m = 0`,
    which was FALSE for a NULL `L` (`NULL AND FALSE`), so `a <> 1.5` kept a NULL
    row (#2664). The reference (the eval check) and DuckDB running the written SQL
    (the round-trip check) agree with DuckDB on the query, as a value and under NOT."""
    from sverify_dev.lift import check

    for query in (
        f"SELECT {a} {op} {b} AS r FROM t",
        f"SELECT count(*) AS r FROM t WHERE NOT ({a} {op} {b})",
    ):
        result = check(query, {"t": _NULLS})
        assert result.ok, f"{query}: {result.stage}: {result.detail}"


def test_a_filter_on_not_equal_across_scales_drops_null_rows():
    """`t.i != 1.5` is NULL for a NULL `i`, so the filter drops the row on DuckDB (#2664)."""
    c = sv.connect()
    c.put("t", _NULLS.select(["i"]))
    t = c.table("t")
    got = sv.verify(t.filter(t.i != D("1.5"))).run(c, "duckdb")
    assert sorted(got.column("i").to_pylist()) == [-2, 1, 2, 3]


@pytest.mark.parametrize("p", [35, 36, 38])
def test_the_average_of_a_wide_decimal_is_refused(p):
    """A decimal `AVG` is a `DECIMAL(p + 4, s + 4)`, which 38 digits hold up to p = 34;
    beyond it the model had no overflow check (#1497), so the parser refuses."""
    c = sv.connect()
    c.put("t", pa.table({"g": [1, 1], "v": pa.array([D(1), D(2)], pa.decimal128(p, 0))}))
    t = c.table("t")
    with pytest.raises(
        Exception, match="more than 34 digits.*cast the argument to DECIMAL\\(34, s\\)"
    ):
        sv.verify(t.group_by("g").aggregate(m=t.v.mean()))


def test_the_average_of_a_wide_decimal_goes_through_a_cast_to_34_digits():
    """The way through the refusal: `AVG` of the argument cast to `DECIMAL(34, 0)`. The cast
    is checked, so it reports its overflow, and with a bound on the column the plan is
    proved, runs to the exact mean and `Report.output` is the run's `DECIMAL(38, 4)` (#1497)."""
    c = sv.connect()
    rows = [D(10**27 + 1), D(10**27 + 2)]
    c.put("t", pa.table({"g": [1, 1], "v": pa.array(rows, pa.decimal128(38, 0))}))
    t = c.table("t")

    def mean(r, on_inferred):
        return sv.verify(
            t.group_by("g").aggregate(m=t.v.cast("decimal(34, 0)").mean()),
            requires=r,
            on_inferred=on_inferred,
        )

    assert "overflow" in [i.kind for i in mean(None, "off").errors]
    # A bound of 10²⁸ (the literal writer rounds above 28 digits) keeps the cast in range.
    top = ibis.literal(D(10**28), "decimal(29, 0)")
    bottom = ibis.literal(D(-(10**28)), "decimal(29, 0)")
    report = mean([_.v >= bottom, _.v <= top], "ignore")
    # What stays is the group's `SUM` overflow, assumed as for every `SUM` (`Report.assumed`).
    assert [i.kind for i in report.errors if not i.assumed] == []
    assert report.verdict == sv.Verdict.PROVED_WITH_CHECKS
    out = report.run(c, "duckdb")
    assert out.column("m").to_pylist() == [D("1000000000000000000000000001.5000")]
    assert out.schema.field("m").type == pa.decimal128(38, 4)
    assert report.output["m"].precision == 38 and report.output["m"].scale == 4


def test_the_average_of_a_34_digit_decimal_runs_on_duckdb():
    """Large values of the widest `AVG` input: the quotient is computed without a
    product past 38 digits (#1497)."""
    top = D(10**34 - 1)
    rows = {"g": [1, 1], "v": pa.array([top, D(10**34 - 3)], pa.decimal128(34, 0))}
    c = sv.connect()
    c.put("t", pa.table(rows))
    t = c.table("t")
    report = sv.verify(
        t.group_by("g").aggregate(m=t.v.mean()),
        requires={"t": [f"v BETWEEN -{10**34}.0 AND {10**34}.0"]},
    )
    out = report.run(c, "duckdb")
    assert out.column("m").to_pylist() == [D(10**34 - 2)]


def test_the_output_type_of_a_decimal_mean_is_the_one_that_runs():
    c = sv.connect()
    c.put("t", pa.table({"g": [1, 1], "v": pa.array([D("1.5"), D("2.5")], pa.decimal128(20, 18))}))
    t = c.table("t")
    report = sv.verify(t.group_by("g").aggregate(m=t.v.mean()))
    declared = report.output["m"]
    ran = report.run(c).schema.field("m").type
    assert (declared.precision, declared.scale) == (ran.precision, ran.scale)


def test_a_hand_written_decimal_quotient_is_checked_against_its_declared_type(con):
    """#1497: `sverify_decimal_div` of a `DECIMAL(10, 2)` by `1` declared `DECIMAL(5, 2)` can
    hold more digits than it says, so verify reports an overflow; declared `DECIMAL(12, 4)`
    (`p ≥ p₁ + k`) it fits. Both evaluate alike."""
    import ibis.expr.datatypes as dt

    from sverify.ibis_substrait.core import DecimalDiv

    def quotient(p: int, s: int) -> ibis.Table:
        one = ibis.literal(1, "int64").op()
        return T.select(r=DecimalDiv(T.a.op(), one, dt.Decimal(p, s)).to_expr())  # type: ignore[abstract]

    assert [i.kind for i in sv.verify(quotient(5, 2), on_inferred="off").errors] == ["overflow"]
    assert sv.verify(quotient(12, 4), on_inferred="off").errors == []
    assert lean(con, quotient(12, 4))[0] == ("12.3500",)


@settings(max_examples=300, deadline=None)
@given(
    u=st.integers(-(10**30), 10**30),
    n=st.integers(-(10**6), 10**6).filter(lambda x: x != 0),
    sa=st.sampled_from([0, 2, 6]),
)
def test_the_duckdb_quotient_is_the_models_rounding_half_away(u, n, sa):
    """`decimalAvgs`: `sum / count` at scale `sa + 4`, rounded half away from zero,
    on negative sums and at the half (#1497); the writer splits the quotient so no
    product passes 38 digits."""
    from fractions import Fraction

    from sverify.sql.core import Dec
    from sverify_duckdb.dialect import DUCKDB

    k = Dec(38, sa + 4)
    a = DUCKDB.cast(f"'{D(f'{u}e{-sa}'):f}'", Dec(38, sa))
    sql = DUCKDB.decimal_div(a, str(n), sa, k)
    row = duckdb.connect().execute(f"SELECT {sql}").fetchone()
    assert row is not None
    got = row[0]
    exact = Fraction(u * 10**4, n)
    mag = (2 * abs(exact) + 1) // 2  # half away from zero, on the magnitude
    want = D(f"{(1 if exact >= 0 else -1) * int(mag)}e{-(sa + 4)}")
    assert got == want, (u, n, sa)


# -- decimal literals of up to 38 digits are written exactly ----------------------------


@pytest.mark.parametrize("digits", [28, 29, 34, 38])
def test_a_decimal_literal_of_up_to_38_digits_round_trips(digits):
    """`Decimal.scaleb` rounds to 28 digits in Python's default context, so a literal
    past them was rounded and then refused as "does not fit"."""
    from sverify.plan_json import decimal_literal

    value = D(10**digits - 1)
    lit = decimal_literal(value, ibis.dtype(f"decimal({digits}, 0)"))["literal"]["decimal"]
    assert int.from_bytes(__import__("base64").b64decode(lit["value"]), "little", signed=True) == (
        10**digits - 1
    )


def test_a_38_digit_decimal_literal_verifies_and_compares_exactly():
    top = D(10**38 - 1)
    c = sv.connect()
    c.put("t", pa.table({"v": pa.array([top, D(10**38 - 2)], pa.decimal128(38, 0))}))
    t = c.table("t")
    report = sv.verify(t.select(hit=t.v == ibis.literal(top, "decimal(38, 0)")))
    assert report.run(c, "duckdb").column("hit").to_pylist() == [True, False]


# -- #2668: a decimal of scale 20 or more on DuckDB ------------------------------


@pytest.mark.parametrize("s", [0, 1, 19, 20, 21, 30, 37, 38])
def test_a_decimal_of_any_scale_writes_its_unscaled_integer_on_duckdb(s):
    """`_unscaled` gives `x · 10ˢ` exactly at full width, where `f · 10ˢ` of the
    fraction raised from scale 20 on (#2668): the largest values, both signs,
    tens and NULL."""
    from sverify_duckdb.dialect import DuckDBDialect

    big = 10**38 - 1
    units = [0, 1, -1, big, -big, 10**s // 2, -(10**s) // 3, big // 7, 5 * 10 ** min(s, 37)]
    values = [D(f"{u}e-{s}") for u in units if abs(u) <= big] + [None]
    con = duckdb.connect()
    con.register("t", pa.table({"x": pa.array(values, pa.decimal128(38, s))}))
    got = con.sql(f"SELECT x, {DuckDBDialect._unscaled('x', s)} FROM t").fetchall()
    wide = Context(prec=80)
    assert [u for _, u in got] == [None if x is None else int(x.scaleb(s, wide)) for x, _ in got]


@pytest.mark.parametrize("s", [20, 30, 36])
def test_comparing_and_averaging_decimals_of_a_wide_scale_runs_on_duckdb(s):
    """A comparison across scales and a decimal `AVG` read `_unscaled`, which
    raised on DuckDB from scale 20 on (#2668); the eval and round-trip checks agree now."""
    from sverify_dev.lift import check

    wide = [D("0.5"), D("-0.25"), None, D("0.1"), D("-0.999")]
    t = pa.table(
        {
            "a": pa.array(
                [D("0.50"), D("-0.25"), D("1.00"), None, D("-1.00")], pa.decimal128(38, 2)
            ),
            "g": pa.array([1, 1, 2, 2, 2], pa.int64()),
            "b": pa.array([v and v.scaleb(0) for v in wide], pa.decimal128(38, s)),
        }
    )
    for query in (
        "SELECT a = b AS r, a < b AS s, b < a AS u, a <> b AS v, g <= b AS w FROM t",
        "SELECT g, avg(CAST(b AS DECIMAL(30, 20))) AS m FROM t GROUP BY g",
    ):
        result = check(query, {"t": t})
        assert result.ok, f"{query}: {result.stage}: {result.detail}"


#: The edge of a double's cast, the double below it, and the type (#5502): the double nearest
#: 10^38 and 10^23 is smaller than the power, that nearest 10^25 larger, and 100 is one.
ENDS = [
    (1e28, 9.999999999999997e27, 38, 10),
    (1e38, 9.999999999999998e37, 38, 0),
    (1e22, 9.999999999999998e21, 23, 1),
    (1e25, 9.999999999999999e24, 25, 0),
    (99.5, 99.49999999999999, 2, 0),
]


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize(("edge", "below", "p", "s"), ENDS)
def test_a_double_cast_ends_where_duckdbs_does(edge, below, p, s, engine):
    """Ruling 546: a bound that names the edge proves nothing, and DuckDB stops there, as does
    the cast sverify writes for Polars. One double lower the cast is proved and runs."""
    schema = pa.schema([pa.field("x", pa.float64(), False)])

    def verify(end: float) -> sv.Report:
        return sv.verify(
            f"SELECT CAST(x AS DECIMAL({p}, {s})) AS r FROM t",
            tables={"t": schema},
            requires={"t": [f"x BETWEEN {-end!r} AND {end!r}"]},
            counterexamples=0,
        )

    con = connect()
    con.put("t", pa.table({"x": [edge, -edge]}, schema=schema))
    loose = verify(edge)
    assert [e.kind for e in loose.errors] == ["cast out of range"], loose.errors
    stops = "(?i)could not cast|out of range|leaves DECIMAL"
    with pytest.warns(UserWarning), pytest.raises(Exception, match=stops):
        loose.run(con, engine, unverified=True)
    con.put("t", pa.table({"x": [below, -below]}, schema=schema))
    kept = verify(below)
    assert kept.verdict == sv.Verdict.PROVED, kept.errors
    got = kept.run(con, engine).column("r").to_pylist()
    # `-` and `abs` of a `Decimal` round to 28 digits.
    assert got[0] == got[1].copy_negate() and 0 < got[0] < 10 ** (p - s)


@pytest.mark.parametrize("p", [4, 10])
def test_the_hint_of_a_decimal_cast_names_a_bound_that_fits(p):
    sql = f"SELECT CAST(f AS DECIMAL({p}, 2)) AS r FROM t"
    report = sv.verify(sql, tables=SCHEMAS, counterexamples=0)
    assert [e.kind for e in report.errors] == ["cast out of range"]
    again = sv.verify(sql, tables=SCHEMAS, requires=report.suggested_requires, counterexamples=0)
    assert report.suggested_requires and again.verdict == sv.Verdict.PROVED, again.errors


@pytest.mark.parametrize("sql", [True, False], ids=["SQL", "Ibis"])
@pytest.mark.parametrize(
    ("x", "p", "s"), [("1e23", 23, 0), ("-1e23", 23, 0), ("1e38", 38, 0), ("1e28", 38, 10)]
)
def test_a_constant_at_the_end_is_no_decimal(x, p, s, sql):
    """Reviewer A's case on #5502: the lift folded `1e23` to a literal of the type, so nothing
    judged the cast. DuckDB stops on each."""
    con = connect()
    with pytest.raises(duckdb.ConversionException):
        duckdb.connect().execute(f"SELECT CAST({x}::DOUBLE AS DECIMAL({p}, {s}))").fetchall()
    con.put("t", pa.table({"i": pa.array([1], pa.int64())}))
    t = ibis.table({"i": "int64"}, name="t")
    query = (
        f"SELECT CAST({x}::DOUBLE AS DECIMAL({p}, {s})) AS r FROM t"
        if sql
        else t.select(r=ibis.literal(float(x), type="float64").cast(f"decimal({p}, {s})"))
    )
    try:
        report = sv.verify(query, tables={"t": t} if sql else None, counterexamples=0)
    except sv.errors.UnsupportedError:
        return  # refused before a verdict
    assert report.verdict == sv.Verdict.UNPROVED, report


def test_a_constant_below_the_end_is_still_a_literal():
    sql = "SELECT CAST(5e22::DOUBLE AS DECIMAL(23, 0)) AS r"
    lifted = substrait_json(connect(), sql, "portable")
    assert '"decimal"' in lifted and '"cast"' not in lifted
