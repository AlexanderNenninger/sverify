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

T = ibis.table({"g": "!int64", "x": "!float64", "y": "!float64"}, name="t")
G = T.group_by("g")
MEAN = G.aggregate(a=_.x.mean())
CAP = sv.max_rows(1000)
TENTH = [_.x.between(0, 0.1), CAP]
ENGINES = ["duckdb", "polars", "spark"]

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
