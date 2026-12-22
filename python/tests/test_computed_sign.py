"""The sign of a double computed from one an engine rounds (#5205).

`a` is `AVG(x)` over three rows of 0.1, with `x` in [0, 0.1]: the exact mean is 0.1, and
the engines give 0.10000000000000002."""

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import routes

T = ibis.table({"g": "!int64", "x": "!float64"}, name="t")
SUMS = T.group_by("g").aggregate(s=_.x.sum(), a=_.x.mean(), n=_.count(), sd=_.x.std(how="pop"))
REQUIRES = {"t": [_.x.between(0, 0.1), sv.max_rows(1000)]}

LOST = {
    "0.1 - a": (lambda t: 0.1 - t.a, "v >= 0"),
    "a - 0.1": (lambda t: t.a - 0.1, "v <= 0"),
    "(0.1 - a) * 10": (lambda t: (0.1 - t.a) * 10.0, "v >= 0"),
}
KEPT = {
    "s": (lambda t: t.s, "v >= 0"),
    "a": (lambda t: t.a, "v >= 0"),
    "sd": (lambda t: t.sd, "v >= 0"),
    "s * 2": (lambda t: t.s * 2.0, "v >= 0"),
    "-s": (lambda t: -t.s, "v <= 0"),
    "s / 3": (lambda t: t.s / 3.0, "v >= 0"),
    "s + a": (lambda t: t.s + t.a, "v >= 0"),
    "abs(0.1 - a)": (lambda t: (0.1 - t.a).abs(), "v >= 0"),
    "coalesce(s, 0)": (lambda t: ibis.coalesce(t.s, 0.0), "v >= 0"),
    "greatest(0.1 - a, 0)": (lambda t: ibis.greatest(0.1 - t.a, 0.0), "v >= 0"),
    "least(s, a)": (lambda t: ibis.least(t.s, t.a), "v >= 0"),
}


def report_of(cases, name):
    value, ensures = cases[name]
    return sv.verify(
        SUMS.select("g", v=value(SUMS)), requires=REQUIRES, ensures=[ensures], counterexamples=0
    )


@pytest.mark.parametrize("name", LOST)
def test_a_difference_from_a_mean_has_no_sign_on_the_engines(name):
    report = report_of(LOST, name)
    assert report.verdict == sv.Verdict.PROVED and not report.ensures[0].robust
    for engine in ("duckdb", "polars", "spark"):
        assert routes.choose(report, engine).refused


@pytest.mark.parametrize("name", KEPT)
def test_a_sign_the_operands_give_is_kept(name):
    report = report_of(KEPT, name)
    assert report.verdict == sv.Verdict.PROVED and report.ensures[0].robust


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_kept_sign_holds_on_the_rounded_mean(engine):
    pytest.importorskip(engine)
    con = sv.connect()
    schema = pa.schema([pa.field("g", pa.int64(), False), pa.field("x", pa.float64(), False)])
    con.put("t", pa.table({"g": [1] * 3, "x": [0.1] * 3}, schema=schema))
    out = report_of(KEPT, "greatest(0.1 - a, 0)").run(con, engine)
    assert out.column("v").to_pylist()[0] >= 0


def test_a_nested_sum_reads_the_engines_own_terms():
    """`SUM(0.1 - a)`: each term may be below 0 on an engine, so the sum may be too."""
    inner = SUMS.select("g", d=0.1 - SUMS.a)
    report = sv.verify(
        inner.aggregate(v=inner.d.sum()),
        requires=REQUIRES,
        ensures=["v IS NULL OR v >= 0"],
        counterexamples=0,
    )
    assert not report.ensures[0].robust
