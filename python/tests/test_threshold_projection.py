"""A projection that rounds, casts or compares a double (ruling 275, #1849).

#568's threshold rule refuses a filter, grouping key or sort on a double an
engine computes only within a bound. A projection that sends such a double
through a function that jumps (`floor`, a cast to an integer, `=`) decides a
value the same way: Polars's own `/` divides by a constant through its reciprocal
(polars-scalar-divisor), so `49.0 / 49.0` is one ulp below `1` there, and
`floor` of it is `0`. These plans were PROVED and ran on Polars with the wrong
value. sverify now writes the division so that Polars divides exactly, and they run there too
(#6687, ruling 673). Under `semantics="polars"` they stay refused, as `%` and `//` do there. The
frames have 2,000 rows, so Polars's streaming engine takes the reciprocal kernel (a frame shorter
than its thread count divides exactly)."""

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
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


@pytest.mark.parametrize("name", [*JUMPS, "filter"])
def test_a_jump_of_a_quotient_is_refused_under_polars_own_semantics(name):
    pytest.importorskip("polars")
    con = connection()
    t = con.table("t")
    query = t.filter(t.x // 49.0 == 1.0) if name == "filter" else t.select(q=JUMPS[name][0](t))
    report = sv.verify(query, requires=REQUIRES, semantics="polars")
    # A floor of a quotient names its cause, the divisor Polars may hold as one value
    # (ruling 441); a cast, a comparison or a filter has the generic threshold text.
    cause = (
        "may hold as one value" if name == "floor of a quotient" else "rounds, casts or compares"
    )
    with pytest.raises(sv.errors.RouteError, match=cause):
        report.run(con, "polars")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("name", JUMPS)
def test_the_same_plan_runs_where_the_division_is_exact(name, engine):
    make, want = JUMPS[name]
    con = connection()
    report = sv.verify(con.table("t").select(q=make(con.table("t"))), requires=REQUIRES)
    assert report.verdict == sv.Verdict.PROVED
    assert set(report.run(con, engine).column("q").to_pylist()) == {want}


def test_a_precondition_away_from_the_threshold_lifts_the_refusal():
    """`rule_threshold`: `x / 49.0` within its bound of `[2.04, 4.09]` never meets `1`."""
    pytest.importorskip("polars")
    con = sv.connect()
    con.put("t", pa.table({"x": [100.0 + i % 100 for i in range(ROWS)]}))
    t = con.table("t")
    report = sv.verify(
        t.select(q=(t.x / 49.0) == 1.0),
        requires={"t": [_.x.between(100, 200), sv.max_rows(10**6)]},
        semantics="polars",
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

ROW = {"l": [0.5, 49.0], "i": [1, 49], "s": [{"f": 1.0}, {"f": 49.0}], "ll": [[1.0, 49.0]]}

#: Jumps of a quotient inside a lambda, each with its value on `ROW`.
JUMPS_IN_LAMBDAS = {
    "comparison": (T.l.map(lambda e: e / 49.0 >= 1.0), [False, True]),
    "equality": (T.l.map(lambda e: e / 49.0 == 1.0), [False, True]),
    "sign": (T.l.map(lambda e: (e / 49.0 - 1.0).sign()), [-1.0, 0.0]),
    "round": (T.l.map(lambda e: (e / 49.0).round(2)), [0.01, 1.0]),
    "case": (T.l.map(lambda e: ibis.ifelse(e / 49.0 < 1.0, 1, 0)), [1, 0]),
    "reciprocal": (
        T.l.map(lambda e: ibis.ifelse(e > 0, 1.0 / e, 0.0) > 1.0),  # pyrefly: ignore
        [True, False],
    ),
    "filter": (T.l.filter(lambda e: e / 49.0 >= 1.0), [49.0]),
    "integers": (T.i.map(lambda e: e / 49 >= 1.0), [False, True]),
    "struct field": (T.s.map(lambda e: e.f / 49.0 >= 1.0), [False, True]),
    "nested": (T.ll.map(lambda v: v.filter(lambda e: e / 49.0 >= 1.0)), [[49.0]]),
    # An element has no known range, so the clamp doesn't lift the refusal.
    "clamped": (
        T.l.map(lambda e: ibis.least(ibis.greatest(e, 0.0), 49.0) / 49.0 < 1.0),  # pyrefly: ignore
        [True, False],
    ),
    "any element": (T.l.map(lambda e: e / 49.0).contains(1.0), True),
}


def _nested():
    con = sv.connect()
    con.put("t", pa.Table.from_pylist([ROW], schema=pa.schema(list(LISTS.items()))))
    return con


#: `sign` reads its operand three times, in an expression too long for Polars to describe (#6713).
LONG = pytest.param("sign", marks=pytest.mark.polars_uninspectable)


@pytest.mark.parametrize("name", [*(n for n in JUMPS_IN_LAMBDAS if n != "sign"), LONG])
def test_a_jump_in_a_lambda_runs_over_an_exact_quotient(name):
    """The rule holds wherever the function sits (#6669, ruling 670), and the lambda's quotient is
    exact as a column's is (#6687). Under Polars's own semantics it isn't."""
    pytest.importorskip("sverify_polars")
    make, want = JUMPS_IN_LAMBDAS[name]
    report = sv.verify(T.select(q=make), counterexamples=0)
    assert report.verdict in (sv.Verdict.PROVED, sv.Verdict.PROVED_WITH_CHECKS)
    assert report.run(_nested(), "polars").column("q").to_pylist() == [want]
    own = sv.verify(T.select(q=make), counterexamples=0, semantics="polars")
    with pytest.raises(sv.errors.RouteError, match="rounds, casts or compares"):
        own.run(_nested(), "polars")


CUBES = T.l.map(lambda e: e**3)  # Polars multiplies, up to 2 ulp from the portable `pow`


@pytest.mark.parametrize(
    "make",
    [
        pytest.param(T.l.map(lambda e: e**3 >= 1.0), id="in a lambda"),
        pytest.param(T.l == CUBES, id="list equality"),
        pytest.param(T.l > CUBES, id="list order"),
        pytest.param(ibis.ifelse(T.l == CUBES, 1, 0), id="CASE"),
        pytest.param(CUBES.nullif(T.l), id="NULLIF"),
        pytest.param(CUBES.isin([T.l]), id="IN"),
        pytest.param(CUBES.contains(1.0), id="contains"),
    ],
)
def test_a_comparison_of_rounded_doubles_in_a_list_is_refused(make):
    """#6686: only a comparison of plain doubles counted, so one of lists of them ran."""
    pytest.importorskip("sverify_polars")
    report = sv.verify(T.select(q=make), counterexamples=0)
    with pytest.raises(sv.errors.RouteError, match="rounds, casts or compares"):
        report.run(_nested(), "polars")


@pytest.mark.parametrize("engine", ["duckdb", "spark"])
@pytest.mark.parametrize("name", JUMPS_IN_LAMBDAS)
def test_the_rule_is_met_in_a_lambda_where_the_division_is_exact(name, engine):
    """These engines take no lambda (#348) or struct yet, which is the one reason they give."""
    pytest.importorskip(f"sverify_{engine}")
    report = sv.verify(T.select(q=JUMPS_IN_LAMBDAS[name][0]), counterexamples=0)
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
