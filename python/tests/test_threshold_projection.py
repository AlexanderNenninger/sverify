"""A projection that rounds, casts or compares a double (ruling 275, #1849).

#568's threshold rule refuses a filter, grouping key or sort on a double an
engine computes only within a bound. A projection that sends such a double
through a function that jumps (`floor`, a cast to an integer, `=`) decides a
value the same way: Polars divides by a constant through its reciprocal
(polars-scalar-divisor), so `49.0 / 49.0` is one ulp below `1` there, and
`floor` of it is `0`. These plans were PROVED and ran on Polars with the wrong
value; the route now refuses them where the double is not exact, and runs
them where it is (DuckDB's division is IEEE's). The frames have 2,000 rows, so
Polars's streaming engine takes the reciprocal kernel (a frame shorter than its
thread count divides exactly)."""

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import routes

ROWS = 2000
REQUIRES = {"t": [_.x.between(1, 100), sv.max_rows(10**6)]}

#: Each plan, with the reference's value of its one column.
JUMPS = {
    "floor of a quotient": (lambda t: t.x // 49.0, 1),
    "cast of a quotient to an integer": (lambda t: (t.x / 49.0).cast("int64"), 1),
    "comparison of a quotient": (lambda t: (t.x / 49.0) == 1.0, True),
}


def connection():
    con = sv.connect()
    con.put("t", pa.table({"x": [49.0] * ROWS}))
    return con


@pytest.mark.parametrize("name", JUMPS)
def test_a_jump_of_a_reciprocal_quotient_is_refused_on_polars(name):
    pytest.importorskip("polars")
    make, _want = JUMPS[name]
    con = connection()
    report = sv.verify(con.table("t").select(q=make(con.table("t"))), requires=REQUIRES)
    # A floor of a quotient names its cause, the divisor Polars may hold as one value
    # (ruling 441); a cast or a comparison has the generic threshold text.
    cause = (
        "may hold as one value" if name == "floor of a quotient" else "rounds, casts or compares"
    )
    with pytest.raises(sv.errors.RouteError, match=cause):
        report.run(con, "polars")


@pytest.mark.parametrize("name", JUMPS)
def test_the_same_plan_runs_where_the_division_is_exact(name):
    make, want = JUMPS[name]
    con = connection()
    report = sv.verify(con.table("t").select(q=make(con.table("t"))), requires=REQUIRES)
    assert report.verdict == sv.Verdict.PROVED
    assert set(report.run(con, "duckdb").column("q").to_pylist()) == {want}


def test_a_precondition_away_from_the_threshold_lifts_the_refusal():
    """`rule_threshold`: `x / 49.0` within its bound of `[2.04, 4.09]` never meets `1`."""
    pytest.importorskip("polars")
    con = sv.connect()
    con.put("t", pa.table({"x": [100.0 + i % 100 for i in range(ROWS)]}))
    t = con.table("t")
    report = sv.verify(
        t.select(q=(t.x / 49.0) == 1.0), requires={"t": [_.x.between(100, 200), sv.max_rows(10**6)]}
    )
    assert set(report.run(con, "polars").column("q").to_pylist()) == {False}


@pytest.mark.parametrize(
    "make",
    [
        pytest.param(lambda t: t.x.sum().cast("int64"), id="cast(sum(x) AS BIGINT)"),
        pytest.param(lambda t: t.x.mean().round(), id="round(avg(x))"),
    ],
)
def test_a_jump_of_a_double_aggregate_is_refused_where_its_bound_is_positive(make):
    """A double `SUM` or `AVG` adds in the engine's order, within the plan's bound of
    the reference's correctly rounded value: an integer or rounded value of it is
    not decided by that bound."""
    t = ibis.table({"x": "float64"}, name="t")
    report = sv.verify(t.aggregate(q=make(t)), requires=REQUIRES)
    con = sv.connect()
    con.put("t", pa.table({"x": [0.1] * ROWS}))
    with pytest.raises(sv.errors.RouteError, match="rounds, casts or compares"):
        report.run(con, "duckdb")


LISTS = {
    "l": pa.list_(pa.float64()),
    "i": pa.list_(pa.int64()),
    "s": pa.list_(pa.struct([("f", pa.float64())])),
    "ll": pa.list_(pa.list_(pa.float64())),
}
T = ibis.table(ibis.Schema.from_pyarrow(pa.schema(list(LISTS.items()))), name="t")

#: Jumps of a quotient inside a lambda.
JUMPS_IN_LAMBDAS = {
    "comparison": T.l.map(lambda e: e / 49.0 >= 1.0),
    "equality": T.l.map(lambda e: e / 49.0 == 1.0),
    "sign": T.l.map(lambda e: (e / 49.0 - 1.0).sign()),
    "round": T.l.map(lambda e: (e / 49.0).round(2)),
    "case": T.l.map(lambda e: ibis.ifelse(e / 49.0 > 1.0, 1, 0)),
    "reciprocal": T.l.map(lambda e: ibis.ifelse(e > 0, 1.0 / e, 0.0) > 1.0),  # pyrefly: ignore
    "filter": T.l.filter(lambda e: e / 49.0 >= 1.0),
    "integers": T.i.map(lambda e: e / 49 >= 1.0),
    "struct field": T.s.map(lambda e: e.f / 49.0 >= 1.0),
    "nested": T.ll.map(lambda v: v.filter(lambda e: e / 49.0 >= 1.0)),
    # An element has no known range, so the clamp doesn't lift the refusal.
    "clamped": T.l.map(lambda e: ibis.least(ibis.greatest(e, 0.0), 1.0) / 49.0 < 5.0),  # pyrefly: ignore
}


@pytest.mark.parametrize("name", JUMPS_IN_LAMBDAS)
def test_a_jump_in_a_lambda_is_refused_as_on_a_column(name):
    """The rule holds wherever the function sits (#6669, ruling 670): an exact list isn't enough
    where the lambda computes the double itself."""
    pytest.importorskip("sverify_polars")
    report = sv.verify(T.select(q=JUMPS_IN_LAMBDAS[name]), counterexamples=0)
    assert report.verdict in (sv.Verdict.PROVED, sv.Verdict.PROVED_WITH_CHECKS)
    with pytest.raises(sv.errors.RouteError, match="rounds, casts or compares"):
        report.run(sv.connect(), "polars")


@pytest.mark.parametrize("engine", ["duckdb", "spark"])
@pytest.mark.parametrize("name", JUMPS_IN_LAMBDAS)
def test_the_rule_is_met_in_a_lambda_where_the_division_is_exact(name, engine):
    """These engines take no lambda (#348) or struct yet, which is the one reason they give."""
    pytest.importorskip(f"sverify_{engine}")
    report = sv.verify(T.select(q=JUMPS_IN_LAMBDAS[name]), counterexamples=0)
    why = routes.choose(report, engine).why
    assert "no SQL form yet" in why and "rounds, casts or compares" not in why


@pytest.mark.parametrize(
    ("make", "want"),
    [
        pytest.param(T.l.map(lambda e: e >= 1.0), [False, True], id="comparison"),
        pytest.param(T.l.map(lambda e: e * 0.1 >= 1.0), [False, True], id="product"),
        pytest.param(T.l.map(lambda e: e.round(2)), [0.5, 49.0], id="round"),
        pytest.param(T.i.map(lambda e: e >= 2), [False, True], id="integers"),
        pytest.param(T.l.map(lambda e: e / 49.0), [0.5 / 49.0, 1.0], id="quotient itself"),
    ],
)
def test_a_lambda_runs_where_no_jump_reads_a_rounded_double(make, want):
    pytest.importorskip("sverify_polars")
    con = sv.connect()
    row = {"l": [0.5, 49.0], "i": [1, 2], "s": [{"f": 1.0}], "ll": [[1.0]]}
    con.put("t", pa.Table.from_pylist([row], schema=pa.schema(list(LISTS.items()))))
    report = sv.verify(T.select(q=make), counterexamples=0)
    assert report.run(con, "polars").column("q").to_pylist() == [want]


def test_a_function_that_is_exact_on_polars_is_accepted_in_a_lambda():
    """`exp` is exact there and not on Spark, on a column too."""
    pytest.importorskip("sverify_polars")
    pytest.importorskip("sverify_spark")
    small = T.l.map(lambda e: ibis.least(ibis.greatest(e, 0.0), 30.0).exp() <= 3.0)  # pyrefly: ignore
    report = sv.verify(T.select(q=small), counterexamples=0)
    assert not routes.choose(report, "polars").refused
    assert "rounds, casts or compares" in routes.choose(report, "spark").why
