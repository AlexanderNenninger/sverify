"""`Profile.polars` (#444, `engines/polars/Sverify/Polars/Profile.lean`): `//` and
`%` floor, as Polars's own do.

Lean proves that the checker's reading of a call that states
`division_type: FLOOR` is `Polars.floorDiv` and `Polars.floorMod` on 64-bit
integers (`Profile.polars_idiv`, `Profile.polars_imod`). That Polars computes
them is the trusted part, from its facts (polars-int-divide,
polars-int-modulus); these tests run it against Python's `//` and `%`, which
floor too.

A `semantics="polars"` request is reported as pending (#271): the report is
the reference's, and the plan runs on Polars by the translated route, which
`Rel.polars_sound` licenses. The plan states `FLOOR`, and Polars's executor runs
its own `//` and `%` for it, whatever the route.
"""

from __future__ import annotations

import json
import math

import ibis
import numpy as np
import polars as pl
import pyarrow as pa
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from sverify import _support, routes
from sverify.engine import connect, put_table, run_plan, written_plan

MIN, MAX = -(2**63), 2**63 - 1
#: The preconditions `verify` infers: `i >= -9 * 10**18` (so `MIN // -1`
#: cannot overflow) and `j != 0`.
LOW = -9 * 10**18

dividends = st.one_of(st.integers(LOW, MAX), st.sampled_from([LOW, -1, 0, 1, MAX]))
divisors = st.one_of(st.integers(MIN, MAX), st.sampled_from([MIN, -2, -1, 1, 2, MAX])).filter(
    lambda j: j != 0
)


@pytest.fixture(scope="module")
def report() -> sv.Report:
    con = sv.connect()
    con.put("t", pa.table({"i": pa.array([1], pa.int64()), "j": pa.array([1], pa.int64())}))
    t = con.table("t")
    r = sv.verify(
        t.select(m=t.i % t.j, q=t.i // t.j),
        requires={"t": [_.i >= LOW, _.j != 0]},
        semantics="polars",
    )
    assert r.verdict == sv.Verdict.PROVED, str(r)
    return r


@settings(max_examples=50, deadline=None)
@given(rows=st.lists(st.tuples(dividends, divisors), min_size=1, max_size=20))
def test_floor_run_agrees_with_floor_division(report: sv.Report, rows) -> None:
    con = sv.connect()
    i, j = zip(*rows, strict=True)
    con.put("t", pa.table({"i": pa.array(i, pa.int64()), "j": pa.array(j, pa.int64())}))
    out = report.run(con, "polars")
    assert out.column("m").to_pylist() == [a % b for a, b in rows]
    assert out.column("q").to_pylist() == [a // b for a, b in rows]
    assert report.routes["polars"].taken == "translated"


def test_floor_run_over_mixed_signs(report: sv.Report) -> None:
    """A guard-free plan: its `//` and `%` give Polars's own values, floored."""
    rows = [(-7, 2), (7, -2), (-7, -2), (7, 2), (0, 3), (-1, MAX), (LOW, -1), (MAX, MIN)]
    con = sv.connect()
    i, j = zip(*rows, strict=True)
    con.put("t", pa.table({"i": pa.array(i, pa.int64()), "j": pa.array(j, pa.int64())}))
    assert report._guard_free
    out = report.run(con, "polars")
    assert out.column("m").to_pylist() == [a % b for a, b in rows]
    assert out.column("q").to_pylist() == [a // b for a, b in rows]


def test_the_native_route_is_refused_until_the_generated_lowering(report: sv.Report) -> None:
    """The report is the reference's, so `native` (verified under the engine's own
    profile) is not available (#271)."""
    con = sv.connect()
    con.put("t", pa.table({"i": pa.array([1], pa.int64()), "j": pa.array([1], pa.int64())}))
    with pytest.raises(routes.RouteError):
        report.run(con, "polars", route="native")


def test_a_polars_request_reports_its_meaning_under_polars() -> None:
    """The report's `meaning` is the verdict under Polars's own profile (#2545),
    and the rest of the report the portable route's, which runs rest on
    (ruling 308, V1)."""
    con = sv.connect()
    con.put("t", pa.table({"i": pa.array([1], pa.int64()), "j": pa.array([1], pa.int64())}))
    t = con.table("t")
    r = sv.verify(
        t.select(q=t.i // t.j), requires={"t": [_.i >= LOW, _.j != 0]}, semantics="polars"
    )
    assert r.verdict == sv.Verdict.PROVED and r.semantics == "portable"
    assert r.meaning is not None and r.meaning.semantics == "polars"
    assert r.meaning.line(True).startswith("under polars's own profile")


def test_written_plan_states_floor(report: sv.Report) -> None:
    """Lean writes the calls back with their option, and no engine refuses
    them: the SQL writer computes `FLOOR` from truncating operations."""
    plan = json.loads(written_plan(report.internal_plan or ""))
    calls = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            call = node.get("scalarFunction")
            if isinstance(call, dict) and any(
                o.get("name") == "division_type" and o.get("preference") == ["FLOOR"]
                for o in call.get("options", [])
            ):
                calls.append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(plan)
    assert len(calls) == 2
    for engine in ("duckdb", "spark", "snowflake", "polars"):
        _support.check(plan, engine)


def _run_written(report: sv.Report, rows: list[tuple[int, int]], engine: str) -> pa.Table:
    con = connect()
    i, j = zip(*rows, strict=True)
    put_table(con, "t", pa.table({"i": pa.array(i, pa.int64()), "j": pa.array(j, pa.int64())}))
    return run_plan(con, written_plan(report.internal_plan or ""), engine)


@settings(max_examples=50, deadline=None)
@given(rows=st.lists(st.tuples(dividends, divisors), min_size=1, max_size=20))
def test_written_floor_runs_on_duckdb(report: sv.Report, rows) -> None:
    """The written plan on DuckDB, whose `//` and `%` truncate: the SQL
    writer's `FLOOR` (`Expr.floorDivOf`, `Expr.floorModOf`) gives Polars's
    values, which `Profile.polars_idiv` and `Profile.polars_imod` prove are
    the checker's."""
    out = _run_written(report, rows, "duckdb")
    assert out.column("m").to_pylist() == [a % b for a, b in rows]
    assert out.column("q").to_pylist() == [a // b for a, b in rows]


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_written_floor_raises(report: sv.Report, engine: str) -> None:
    """Negative operands and the ends of 64 bits floor; a zero divisor
    raises, and so does `MIN // -1`, whose quotient leaves 64 bits."""
    edges = [(-7, 2), (7, -2), (-7, -2), (0, -3), (MIN, 1), (MIN, 2), (MAX, -1), (MAX, MIN)]
    out = _run_written(report, edges, engine)
    assert out.column("q").to_pylist() == [a // b for a, b in edges]
    assert out.column("m").to_pylist() == [a % b for a, b in edges]
    for bad in ([(1, 0)], [(MIN, -1)]):
        with pytest.raises(Exception, match="(?i)zero|overflow|64 bits"):
            _run_written(report, bad, engine)


def test_routes_from_polars(report: sv.Report) -> None:
    """Translated on Polars, DuckDB and Spark: the report is the reference's
    until the checker reports under each engine's profile (#1288, #271)."""
    assert routes.choose(report, "polars").taken == "translated"
    assert routes.choose(report, "duckdb").taken == "translated"
    assert routes.choose(report, "spark").taken == "translated"


# --- `%` of doubles ------------------------------------------------------------

#: The rows of polars-double-modulus: `x - y * floor(x / y)`, the divisor's sign,
#: and a zero remainder of +0.0 (`-0.0 % y` too).
DOUBLE_ROWS = [
    (7.0, -3.0, -2.0), (-7.0, 3.0, 2.0), (7.0, 3.0, 1.0), (-7.0, -3.0, -1.0),
    (5.5, -2.0, -0.5), (0.0, 3.0, 0.0), (-0.0, 3.0, 0.0), (-4.0, 2.0, 0.0), (49.0, 49.0, 0.0),
]  # fmt: skip


def _double_table() -> pa.Table:
    x, y, _ = zip(*DOUBLE_ROWS, strict=True)
    return pa.table({"x": pa.array(x, pa.float64()), "y": pa.array(y, pa.float64())})


def _double_report(con: sv.Connection, semantics: str, divisor) -> sv.Report:
    t = con.table("t")
    return sv.verify(
        t.select(m=t.x % (t.y if divisor is None else divisor)),
        requires={"t": [_.y != 0, _.x > -1e300, _.x < 1e300, _.y > -1e300, _.y < 1e300]},
        semantics=semantics,
    )


def test_double_modulus_by_a_column_is_refused() -> None:
    """Under `semantics="polars"`, `%` of doubles by a table's column is refused: a
    caller's frame, a partition column or a missing column reaches Polars as one value,
    which it divides by through the reciprocal, and the plan does not show which
    (polars-materialized-divisor, ruling 441, M1). Run as written, a column held at the
    frame's height gives the rows of polars-double-modulus (`Profile.polars_fmod`), zeros
    +0.0."""
    con = sv.connect()
    con.put("t", _double_table())
    report = _double_report(con, "polars", None)
    with pytest.raises(sv.errors.RouteError, match="may hold as one value"):
        report.run(con, "polars")
    out = run_plan(con, written_plan(report.internal_plan or ""), "polars").column("m").to_pylist()
    assert out == [r[2] for r in DOUBLE_ROWS]
    assert all(str(v) == str(float(r[2])) for v, r in zip(out, DOUBLE_ROWS, strict=True))


def _keyed_table() -> pa.Table:
    """3,000 rows in three groups, keyed by the divisor `y`: `49.0 % 49.0` is `0.0` by
    the exact kernel and `49.0` by the reciprocal's (polars-scalar-divisor)."""
    y = [49.0, 7.0, 3.0]
    return pa.table(
        {"x": [49.0 * (i % 7 + 1) for i in range(3000)], "y": [y[i % 3] for i in range(3000)]}
    )


def _keyed_report(con: sv.Connection, value) -> sv.Report:
    t = con.table("t")
    agg = t.group_by("y").aggregate(sx=t.x.max())
    return sv.verify(
        agg.select("y", v=value(agg)),
        requires={"t": [_.y > 1.0, _.y < 1e6, _.x > -1e6, _.x < 1e6]},
        semantics="polars",
    )


def test_double_modulus_by_a_grouping_key() -> None:
    """A grouped aggregate writes its keys one per group, whatever its input holds, so
    `%` by a key divides exactly on Polars and verifies (ruling 441, M3)."""
    con = sv.connect()
    con.put("t", _keyed_table())
    out = _keyed_report(con, lambda a: a.sx % a.y).run(con, "polars").to_pydict()
    assert sorted(zip(out["y"], out["v"], strict=True)) == [(3.0, 1.0), (7.0, 0.0), (49.0, 0.0)]


def test_double_floor_division_by_a_grouping_key() -> None:
    """`//` of doubles by a key is `floor(x / y)` over Polars's exact division: `343.0 //
    49.0` is `7.0` (ruling 441, M3)."""
    con = sv.connect()
    con.put("t", _keyed_table())
    out = _keyed_report(con, lambda a: (a.sx / a.y).floor()).run(con, "polars").to_pydict()
    assert sorted(zip(out["y"], out["v"], strict=True)) == [
        (3.0, float(math.floor(343.0 / 3.0))),
        (7.0, 49.0),
        (49.0, 7.0),
    ]


def test_double_modulus_by_an_aggregate_output() -> None:
    """Over a relation of one row every operand has one row, and Polars divides two of one
    length exactly: `%` of two outputs of a global aggregate verifies (ruling 441, M4)."""
    con = sv.connect()
    con.put("t", _keyed_table())
    t = con.table("t")
    agg = t.aggregate(sx=t.x.max(), sy=t.y.max())
    report = sv.verify(
        agg.select(m=agg.sx % agg.sy),
        requires={"t": [_.y > 1.0, _.y < 1e6, _.x > -1e6, _.x < 1e6]},
        semantics="polars",
    )
    assert report.run(con, "polars").column("m").to_pylist() == [0.0]


def _refused_on_polars(select) -> None:
    con = sv.connect()
    con.put("t", _double_table())
    report = sv.verify(
        select(con.table("t")),
        requires={"t": [_.x > -1e300, _.x < 1e300]},
        semantics="polars",
    )
    with pytest.raises(sv.errors.RouteError, match="may hold as one value"):
        report.run(con, "polars")


def test_double_modulus_by_a_projected_constant_is_refused() -> None:
    """A projected constant reaches `%` as a column Polars holds as one value, and on a
    long frame Polars divides by it as by a literal: `49.0 % 49.0` is `49.0` there, where
    `Profile.polars_fmod` gives `0.0` (#3690, ruling 432). The refusal names the cause
    (ruling 441)."""

    def select(t):
        t = t.mutate(c=ibis.literal(49.0))
        return t.select(m=t.x % t.c)

    _refused_on_polars(select)


def test_double_modulus_by_a_case_of_constants_is_refused() -> None:
    """A `CASE` of constants is one value to Polars's simplifier where its branches agree,
    and not held at the frame's height (ruling 441, M2)."""
    _refused_on_polars(lambda t: t.select(m=t.x % ibis.ifelse(t.x > 0, 49.0, 7.0)))


def test_double_modulus_by_a_context_value_is_refused() -> None:
    """A context value (D80) is bound as a literal when the plan runs (ruling 441, M1)."""
    con = sv.connect()
    con.put("t", _double_table())
    t = con.table("t")
    p = ibis.param(ibis.dtype("float64"))
    report = sv.verify(
        t.select(m=t.x % p),
        requires={"t": [_.x > -1e300, _.x < 1e300], p: [_ > 1.0, _ < 1e6]},
        semantics="polars",
    )
    with pytest.raises(sv.errors.RouteError, match="may hold as one value"):
        report.run(con, "polars", params={p: 49.0})


def test_double_modulus_is_the_floor_formula_over_divide() -> None:
    """Polars's `%` of doubles is `x - d * floor(x / d)` over its own `/`,
    whichever kernel `/` takes (polars-double-modulus): no row differs, for a
    column and a literal divisor, in memory and on streaming."""
    rng = np.random.default_rng(0)
    n = 20_000
    x = rng.standard_normal(n) * 10.0 ** rng.integers(-5, 6, n)
    y = rng.standard_normal(n) * 10.0 ** rng.integers(-5, 6, n)
    df = pl.DataFrame({"x": x, "y": y})
    divisors = (pl.col("y"), pl.lit(7.3), pl.col("y") * 2, pl.col("y").abs(), pl.col("y").max())
    for divisor in divisors:
        for engine in ("in-memory", "streaming"):
            out = (
                df.lazy()
                .select(
                    m=pl.col("x") % divisor,
                    f=pl.col("x") - divisor * (pl.col("x") / divisor).floor(),
                )
                .collect(engine=engine)
            )
            both = out.filter(out["m"].is_not_nan() | out["f"].is_not_nan())
            assert (both["m"] == both["f"]).all(), (divisor, engine)


def test_power_by_a_literal_takes_polars_products_bound() -> None:
    """Polars computes `x ** n` for a literal `n` from 2 to 9 as `n - 1` products, up to
    `n - 1` ulp from the reference's libm `pow` (polars-ulp-arith, #3692). A filter at that
    distance from its threshold keeps other rows on Polars: refused there, not on DuckDB."""
    # math.pow(x, 3) is 7.3901196592786675, and Polars's x ** 3 is 7.390119659278668.
    x = 1.9478274870593495
    t = ibis.table({"x": "!float64"}, name="t")
    report = sv.verify(
        t.filter(t.x**3 <= math.pow(x, 3)).select(q=t.x), requires=[_.x == x], counterexamples=0
    )
    assert report.route("polars").cls == "refused"
    assert report.route("duckdb").cls != "refused"


def test_double_modulus_by_a_literal_is_refused() -> None:
    """A literal divisor is `/` by a scalar (`approx`, polars-scalar-divisor), and the
    `floor` of that quotient jumps where it lands an ulp below an integer: on a long
    frame `49.0 % 49.0` is `49.0` (the fact). Ruling 275 refuses a function that jumps
    on a value within a positive band, as #568 refuses a filter on one."""
    _refused_on_polars(lambda t: t.select(m=t.x % 3.0))


@pytest.mark.parametrize(
    ("x", "y"),
    [
        (1.0, 0.0),  # a zero divisor: Polars gives NaN, the profile raises (D21)
        (1.0, math.inf),
        (math.inf, 3.0),
        (1e308, 1e-10),  # an intermediate that overflows: `-inf`
        (1.7976931348623157e308, 3.0),
        (2.0, 5e-324),  # a subnormal divisor
    ],
)
def test_double_modulus_error_rows_are_refused(x: float, y: float) -> None:
    con = sv.connect()
    con.put("t", pa.table({"x": pa.array([x]), "y": pa.array([y])}))
    t = con.table("t")
    agg = t.group_by("y").aggregate(sx=t.x.max())
    report = sv.verify(
        agg.select(m=agg.sx % agg.y),
        requires={"t": [_.y != 0]},
        semantics="polars",
        on_inferred="warn",
    )
    with pytest.raises(Exception, match="(?i)zero|infinite|overflow|subnormal|domain|precondition"):
        report.run(con, "polars")


def test_double_modulus_is_refused_under_the_reference() -> None:
    """The reference's `%` of doubles truncates (C's `fmod`): no exact form on
    Polars (#1270)."""
    con = sv.connect()
    con.put("t", _double_table())
    report = _double_report(con, "portable", None)
    with pytest.raises(Exception, match="polars-double-modulus"):
        report.run(con, "polars")


def test_the_floor_templates_are_exported_from_lean() -> None:
    """The writer renders Lean's `FLOOR` templates (#1202): the export has the
    three, over fields 0 and 1."""
    from sverify.sql import lowering

    table = lowering.floor_table()
    assert set(table) == {"div", "mod", "fmod"}
    assert table["fmod"]["fn"] == "fsub"
    assert "if" in table["div"]
    assert "if" in table["mod"]
