"""A function with a domain, of a double an engine rounds (#5204): the domain is proved for the
exact value, so the engine's own value must stay inside it too, or the route is refused.

The mean of three 0.1 is 0.10000000000000002 on every engine, so `sqrt(0.1 - mean)` was NaN on
DuckDB and NULL on Polars, although `IS NOT NULL` was proved."""

import math

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import routes
from sverify._stops import INFINITE, route_line
from sverify.report_json import route_json

T = ibis.table({"g": "!int64", "x": "!float64", "y": "!float64"}, name="t")
G = T.group_by("g")
MEAN = G.aggregate(a=_.x.mean())
CAP = sv.max_rows(1000)
TENTH = [_.x.between(0, 0.1), CAP]
ENGINES = ["duckdb", "polars", "spark"]
#: The mean without a row cap has a check of its own on every engine (#6141).
SUM = route_line("overflow to infinity", "sum")
AVG = route_line(INFINITE, "avg")
DIVIDE, MULTIPLY, EXP = (route_line(INFINITE, op) for op in ("divide", "multiply", "exp"))

REFUSED = {
    "sqrt": (0.1 - MEAN.a).sqrt(),
    "ln": (0.1 - MEAN.a + 1e-17).ln(),
    "log10": (0.1 - MEAN.a + 1e-17).log10(),
    "log": (0.1 - MEAN.a + 1e-17).log(2.0),
    "asin": (MEAN.a * 10.0).asin(),
    "acos": (MEAN.a / 0.1).acos(),
}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("name", REFUSED)
def test_an_argument_at_the_edge_of_the_domain_is_refused(name, engine):
    pytest.importorskip(f"sverify_{engine}")
    report = sv.verify(
        MEAN.select("g", v=REFUSED[name]), requires={"t": TENTH}, ensures=["v IS NOT NULL"]
    )
    assert report.verdict == sv.Verdict.PROVED
    assert routes.choose(report, engine).refused


#: The largest double over 1e10: the mean of three such values is one step above it.
EDGE = 1.7976931348623157e298
SCALED = MEAN.a * 1e10
OVERFLOWS = {
    "product": SCALED,
    "sqrt": SCALED.sqrt(),
    "ln": SCALED.ln(),
    "quotient": 1.0 / SCALED,
    "times zero": SCALED * 0.0 + 1.0,
}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("name", OVERFLOWS)
@pytest.mark.parametrize("cap", [[CAP], []], ids=["cap", "no cap"])
def test_an_operation_that_may_overflow_on_the_engine_alone_is_refused(cap, name, engine):
    """The exact mean times 1e10 is at most the largest double, and the engine's mean may lie
    just above, so its product was infinite on DuckDB under a proved verdict."""
    pytest.importorskip(f"sverify_{engine}")
    requires = {"t": [_.x.between(1, EDGE), *cap]}
    report = sv.verify(MEAN.select("g", v=OVERFLOWS[name]), requires=requires)
    assert report.verdict == sv.Verdict.PROVED
    assert routes.choose(report, engine).refused


def refusal(query, requires, engine):
    [text] = routes.realization(
        engine,
        routes.verdict(report := sv.verify(query, requires={"t": requires}), engine),
        report,
    ).problems
    return text


@pytest.mark.parametrize("engine", ENGINES)
def test_the_refusal_names_the_function_or_the_overflow(engine):
    """The checker gives one code for every cause of the threshold rule, so the words follow
    what the plan calls over an aggregate; a sort, a rounding or a rank keeps the general
    text."""
    pytest.importorskip(f"sverify_{engine}")
    for name, called in {"sqrt": "sqrt of", "log": "log of", "acos": "acos of"}.items():
        text = refusal(MEAN.select("g", v=REFUSED[name]), TENTH, engine)
        assert text.startswith(called) and "clear of the edge" in text, text
    lifted = sv.sql("SELECT g, sqrt(0.1 - avg(x)) AS v FROM t GROUP BY g", tables={"t": T})
    assert refusal(lifted, TENTH, engine).startswith("sqrt of")
    edge = [_.x.between(1, EDGE), CAP]
    text = refusal(MEAN.select("g", v=SCALED), edge, engine)
    assert text.startswith("arithmetic on a sum, mean") and "tighter bounds" in text, text
    text = refusal(MEAN.select("g", v=SCALED.ln()), edge, engine)
    assert text.startswith("ln of") and "past the largest double" in text, text
    text = refusal(MEAN.select("g", v=MEAN.a.exp()), [_.x.between(0, 709), CAP], engine)
    assert text.startswith("exp of") and "past the largest double" in text, text
    text = refusal(MEAN.select("g", v=1.0 / (0.1 - MEAN.a + 1e-17)), TENTH, engine)
    assert text.startswith("a division by") and "divisor away from 0" in text, text
    for other in (
        MEAN.order_by("a").limit(1),
        MEAN.select("g", v=(MEAN.a * 3.0).round()),
        MEAN.select("g", v=ibis.rank().over(order_by=MEAN.a) + 1),
    ):
        text = refusal(other, TENTH, engine)
        assert text.startswith("a filter, grouping key or sort on a double"), text


def marked(report, engine=None):
    """The (path, slot) pairs of the root the engine's run leaves unchecked (`Report._marks_of`)."""
    from sverify.engine import written_plan

    plan = written_plan(report.internal_plan)

    def slots(node, path=()):
        here = {(path, i) for i in node["slots"]}
        return here.union(*(slots(n, (*path, k)) for k, n in enumerate(node["inputs"])))

    return slots(report._marks_of(plan, engine or "") or {"slots": [], "inputs": []})


RECIPROCAL = MEAN.select("g", v=1.0 / MEAN.a)
SUMS = T.group_by("g").aggregate(s=_.x.sum(), c=_.x.count())
QUOTIENT = SUMS.select("g", v=SUMS.s / SUMS.c.cast("float64"))
BIG = [_.x.between(1, 1e300)]


def test_a_route_lists_the_check_it_keeps_where_the_engine_is_not_shown_finite():
    """`1.0 / avg(x)` with no row cap has no finite range for the engine's mean, and DuckDB's run
    keeps the quotient's check against an infinity (#5230); every route says so, in its line and
    its JSON, and the other engines always write it (#6141). The mean has a check of its own."""
    report = sv.verify(RECIPROCAL, requires={"t": BIG})
    assert report.verdict == sv.Verdict.PROVED
    route = routes.choose(report, "duckdb")
    assert not route.refused
    assert route.kept_checks == (DIVIDE, AVG)
    assert f"checks at run time: {DIVIDE}, {AVG}" in str(route)
    assert marked(report) - marked(report, "duckdb")
    assert marked(report, "duckdb") <= marked(report)
    assert route_json(route)["kept_checks"] == [DIVIDE, AVG]
    for engine in ("polars", "spark"):
        assert set(routes.choose(report, engine).kept_checks) >= {DIVIDE, AVG}


def test_a_quotient_by_a_count_keeps_only_the_sums_check():
    """A double over a count cannot overflow, whatever the sum is. The sum itself may
    (ruling 578)."""
    report = sv.verify(QUOTIENT, requires={"t": BIG})
    assert routes.choose(report, "duckdb").kept_checks == (SUM,)
    assert marked(report, "duckdb") == marked(report)


def test_a_range_that_shows_the_operation_finite_keeps_nothing():
    """With a row cap the engine's mean has a range, and a product it shows finite goes
    without the check."""
    report = sv.verify(MEAN.select("g", v=MEAN.a * 100.0), requires={"t": [_.x.between(0, 1), CAP]})
    assert routes.choose(report, "duckdb").kept_checks == ()
    assert marked(report, "duckdb") == marked(report)


#: Small enough that the checker proves the sum finite as well.
HUGE = [_.x.between(0, 1e290)]


@pytest.mark.parametrize(
    ("factor", "kept"),
    [(1e17, (AVG,)), (1e18, (MULTIPLY, AVG)), (1.797e18, None)],
    ids=["finite at three times the bound", "between", "at the largest double"],
)
def test_an_uncapped_mean_is_at_most_three_times_its_values(factor, kept):
    """The engine's mean is at most three times the size of its values (`FitSum.mean_size`,
    ruling 532). A product that stays finite there runs without its check, one that only the exact
    mean keeps finite runs with it, and one at the edge for the exact mean is refused."""
    report = sv.verify(MEAN.select("g", v=MEAN.a * factor), requires={"t": HUGE})
    assert report.verdict == sv.Verdict.PROVED
    route = routes.choose(report, "duckdb")
    assert route.refused == (kept is None)
    if kept is not None:
        assert route.kept_checks == kept
        assert (marked(report, "duckdb") == marked(report)) == (MULTIPLY not in kept)


def test_a_windowed_mean_has_the_same_size():
    """No engine sums a window's frame by adding and taking away (`windowSumsBounded`)."""
    mean = T.mutate(a=_.x.mean().over(group_by="g"))
    for factor, kept in ((1e17, (AVG,)), (1e18, (MULTIPLY, AVG))):
        report = sv.verify(mean.select("g", v=mean.a * factor), requires={"t": HUGE})
        assert routes.choose(report, "duckdb").kept_checks == kept


def test_exp_of_a_mean_has_its_three_zones_too():
    """`exp` is the one function of one argument that can overflow: finite up to 709."""
    for top, kept in ((200, (AVG,)), (400, (EXP, AVG))):
        report = sv.verify(MEAN.select("g", v=MEAN.a.exp()), requires={"t": [_.x.between(0, top)]})
        assert report.verdict == sv.Verdict.PROVED
        route = routes.choose(report, "duckdb")
        assert not route.refused and route.kept_checks == kept, top


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("over", ["group", "window"])
def test_a_mean_whose_sum_overflows_raises_under_an_operation_without_a_check(over, engine):
    """The size of a mean holds where its sum does not overflow. Four values of 5.9e307 add up past
    the largest double, and the aggregate's own check, which the route lists, stops the run. The
    product keeps none."""
    pytest.importorskip(f"sverify_{engine}")
    con = sv.connect()
    schema = pa.schema(
        [pa.field(c, pa.int64() if c == "g" else pa.float64(), False) for c in "gxy"]
    )
    con.put("t", pa.table({"g": [1] * 4, "x": [5.9e307] * 4, "y": [1.0] * 4}, schema=schema))
    mean = MEAN if over == "group" else T.mutate(a=_.x.mean().over(group_by="g"))
    report = sv.verify(mean.select("g", v=mean.a * 0.5), requires={"t": [_.x.between(0, 5.9e307)]})
    assert routes.choose(report, engine).kept_checks == (AVG,)
    with pytest.raises(Exception, match=r"(?i)overflow|infinit"):
        report.run(con, engine)


#: Just below the largest double over 1e100: by 0.01 %, and by one part in 1e15.
NEAR, AT = 1.7975e208, 1.797693134862315e208


@pytest.mark.parametrize("engine", ENGINES)
def test_a_row_cap_checks_the_overflow_against_a_proved_bound(engine):
    """What the release notes advise for #5230: below about 2.6e120 a row cap bounds the engine's
    mean, so a product 0.01 % below the largest double runs, which is refused without a cap, and
    one within the bound's reach is refused with it."""
    pytest.importorskip(f"sverify_{engine}")
    con = sv.connect()
    schema = pa.schema(
        [pa.field(c, pa.int64() if c == "g" else pa.float64(), False) for c in "gxy"]
    )
    con.put("t", pa.table({"g": [1] * 3, "x": [1e100] * 3, "y": [1.0] * 3}, schema=schema))
    bound = _.x.between(1, 1e100)
    near, at = (MEAN.select("g", v=MEAN.a * k) for k in (NEAR, AT))
    report = sv.verify(near, requires={"t": [bound, CAP]})
    assert report.run(con, engine).column("v").to_pylist() == [pytest.approx(1e100 * NEAR)]
    for query, requires in ((near, [bound]), (at, [bound, CAP])):
        report = sv.verify(query, requires={"t": requires})
        assert report.verdict == sv.Verdict.PROVED
        assert routes.choose(report, engine).refused


SQUARES = G.aggregate(s=(T.x * T.x).sum(), m=(T.x * T.x).mean(), z=(T.y * T.y).sum(), n=_.count())
SUMS = G.aggregate(s=T.x.sum(), m=T.x.mean(), d=T.y.sum())
MOMENTS = G.aggregate(s=T.x.var(how="pop"))
MEANS = G.aggregate(m=T.x.mean(), d=T.y.mean())
RATIO = MEANS.select("g", v=MEANS.m / MEANS.d)
LOW = [_.x >= 0.01, _.y >= 0.01]
BOTH = [_.x.between(0.01, 1e6), _.y.between(0.01, 1e6), sv.max_rows(1_000_000)]

#: The everyday forms: each plan, its preconditions and its value on the rows below.
KEPT = {
    "norm": (SQUARES.select("g", v=SQUARES.s.sqrt()), LOW, math.sqrt(14)),
    "root mean square": (SQUARES.select("g", v=SQUARES.m.sqrt()), LOW, math.sqrt(14 / 3)),
    "sum over count": (
        SQUARES.select("g", v=(SQUARES.s / SQUARES.n).sqrt()),
        LOW,
        math.sqrt(14 / 3),
    ),
    "norm of two": (SQUARES.select("g", v=(SQUARES.s + SQUARES.z).sqrt()), LOW, math.sqrt(49)),
    "root of a variance": (
        MOMENTS.select("g", v=MOMENTS.s.sqrt()),
        [_.x.between(-1e3, 1e3)],
        math.sqrt(2 / 3),
    ),
    "ln of a sum": (SUMS.select("g", v=SUMS.s.ln()), BOTH, math.log(6)),
    "log10 of a sum": (SUMS.select("g", v=SUMS.s.log10()), BOTH, math.log10(6)),
    "ln of a mean": (MEAN.select("g", v=MEAN.a.ln()), [_.x.between(1, 1e6)], math.log(2)),
    "ln of a sum and one": (SUMS.select("g", v=(SUMS.s + 1.0).ln()), LOW, math.log(7)),
    "clamped at the edge": (
        MEAN.select("g", c=ibis.greatest(2.0 - MEAN.a, 0.0)).select("g", v=_.c.sqrt()),
        [_.x.between(1, 3), CAP],
        0.0,
    ),
    "scaled mean": (MEAN.select("g", v=MEAN.a * 100.0), [_.x.between(1, 1e6)], 200.0),
    "mean and one": (MEAN.select("g", v=MEAN.a + 1.0), [_.x.between(1, 1e6)], 3.0),
    "one over a mean": (MEAN.select("g", v=1.0 / MEAN.a), [_.x.between(1, 1e6)], 0.5),
    "scaled mean, capped": (MEAN.select("g", v=MEAN.a * 100.0), [_.x.between(1, 1e6), CAP], 200.0),
    "root of a scaled mean": (
        MEAN.select("g", v=(MEAN.a * 2.0).sqrt()),
        [_.x.between(1, 1e6)],
        2.0,
    ),
    "exp of a large mean": (
        MEAN.select("g", v=(MEAN.a - 2.0).exp()),
        [_.x.between(1, 700)],
        1.0,
    ),
    "exp of a mean": (MEAN.select("g", v=MEAN.a.exp()), [_.x.between(1, 3)], math.exp(2)),
    "ratio of means": (RATIO, [_.x.between(1, 1e6), _.y.between(1, 1e6)], 2 / 3),
    "ratio of sums": (SUMS.select("g", v=SUMS.s / SUMS.d), BOTH, 6 / 9),
    "root away from the edge": (
        MEAN.select("g", v=(4.0 - MEAN.a).sqrt()),
        [_.x.between(1, 3), CAP],
        math.sqrt(2),
    ),
    "ln away from the edge": (
        MEAN.select("g", v=(4.0 - MEAN.a).ln()),
        [_.x.between(1, 3), CAP],
        math.log(2),
    ),
}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("name", KEPT)
def test_an_everyday_form_still_runs(name, engine):
    pytest.importorskip(f"sverify_{engine}")
    query, requires, want = KEPT[name]
    con = sv.connect()
    schema = pa.schema(
        [pa.field("g", pa.int64(), False)] + [pa.field(c, pa.float64(), False) for c in "xy"]
    )
    rows = {"g": [1, 1, 1], "x": [1.0, 2.0, 3.0], "y": [3.0, 1.0, 5.0]}
    con.put("t", pa.table(rows, schema=schema))
    report = sv.verify(query, requires={"t": requires})
    out = report.run(con, engine)
    assert out.column("v").to_pylist() == [pytest.approx(want)]


@pytest.mark.parametrize("engine", ENGINES)
def test_a_domain_held_by_a_step_without_a_theorem_is_tested(engine):
    """The sum's own column rests on the sum's theorems; a sum divided by a count, on the step
    that carries its sign through the quotient (ruling 521, J7)."""
    pytest.importorskip(f"sverify_{engine}")

    def because(name):
        query, requires, _want = KEPT[name]
        report = sv.verify(query, requires={"t": requires}, ensures=["v IS NOT NULL"])
        found = (routes.verdict(report, engine) or {})["tested_because"]
        return "domain_by_rule" in found, engine in report.ensures[0].robust_on

    # Whether the route is tested for it, and whether the postcondition is claimed by proof.
    assert because("norm") == (False, True)
    assert because("sum over count") == (True, False)


#: The least positive double, a subnormal, and the least normal one.
TINY, NORMAL = 5e-324, 2.2250738585072014e-308


@pytest.mark.parametrize("engine", ENGINES)
def test_a_sum_and_a_mean_of_positive_values_stay_positive(engine):
    """What a logarithm and a divisor rest on (ruling 521, J4), on values chosen against it: a
    sum of subnormals beside large values in several orders, and the mean of many of the least
    values the rule allows."""
    pytest.importorskip(f"sverify_{engine}")
    small = [TINY] * 40 + [NORMAL, 3 * TINY, 1e6, 2.0**-900]
    groups = [small, small[::-1], small[20:] + small[:20], [TINY], [2.0**-900] * 5000]
    rows = [(g, v) for g, values in enumerate(groups) for v in values]
    schema = pa.schema(
        [
            pa.field(c, t, False)
            for c, t in zip("gxy", (pa.int64(), pa.float64(), pa.float64()), strict=True)
        ]
    )
    con = sv.connect()
    con.put(
        "t",
        pa.table(
            {"g": [g for g, _v in rows], "x": [v for _g, v in rows], "y": [v for _g, v in rows]},
            schema=schema,
        ),
    )
    bounds = [_.x.between(TINY, 1e6), _.y.between(TINY, 1e6), sv.max_rows(10_000)]
    requires = {"t": bounds}
    out = sv.verify(SUMS.select("g", v=SUMS.s.ln()), requires=requires).run(con, engine)
    assert len(out) == len(groups) and all(map(math.isfinite, out.column("v").to_pylist()))
    # Polars raises on a subnormal divisor, which only the fourth group has.
    ratio = SUMS.filter(SUMS.g != 3).select("g", v=SUMS.s / SUMS.d)
    out = sv.verify(ratio, requires=requires).run(con, engine)
    assert out.column("v").to_pylist() == [pytest.approx(1.0)] * (len(groups) - 1)
    least = con.table("t").filter(_.x >= 2.0**-900)
    query = least.group_by("g").aggregate(a=_.x.mean()).select("g", v=_.a.ln())
    out = sv.verify(query, requires={"t": [_.x.between(TINY, 1e6)]}).run(con, engine).to_pylist()
    assert all(math.isfinite(r["v"]) for r in out)
