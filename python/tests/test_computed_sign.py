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
SUMS = T.group_by("g").aggregate(
    s=_.x.sum(),
    a=_.x.mean(),
    n=_.count(),
    sd=_.x.std(how="pop"),
    var=_.x.var(how="pop"),
    sq=(_.x * _.x).sum(),
)
CAP = sv.max_rows(1000)
REQUIRES = {"t": [_.x.between(0, 0.1), CAP]}

LOST = {
    "0.1 - a": (lambda t: 0.1 - t.a, "v >= 0"),
    "a - 0.1": (lambda t: t.a - 0.1, "v <= 0"),
    "(0.1 - a) * 10": (lambda t: (0.1 - t.a) * 10.0, "v >= 0"),
}
KEPT = {
    "s": (lambda t: t.s, "v >= 0"),
    "a": (lambda t: t.a, "v >= 0"),
    "sd": (lambda t: t.sd, "v IS NULL OR v >= 0"),
    "var": (lambda t: t["var"], "v IS NULL OR v >= 0"),
    "s * 2": (lambda t: t.s * 2.0, "v >= 0"),
    "-s": (lambda t: -t.s, "v <= 0"),
    "sq / n": (lambda t: t.sq / t.n, "v >= 0"),
    "s / 3": (lambda t: t.s / 3.0, "v >= 0"),
    "case n > 0": (lambda t: ibis.cases((t.n > 0, t.s / t.n)), "v IS NULL OR v >= 0"),
    "case n > 0 else a": (
        lambda t: ibis.cases((t.n > 0, t.s / t.n), else_=t.a),
        "v >= 0",
    ),
    "coalesce(case n > 0, 0)": (
        lambda t: ibis.coalesce(ibis.cases((t.n > 0, t.s / t.n)), 0.0),
        "v >= 0",
    ),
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
    assert report.ensures[0].proved and not report.ensures[0].robust
    for engine in ("duckdb", "polars", "spark"):
        assert routes.choose(report, engine).refused


@pytest.mark.parametrize("name", KEPT)
def test_a_sign_the_operands_give_is_kept(name):
    """A measure's own column rests on the theorem of its sum, and is proved on the engines;
    a sign carried through an expression counts as tested (ruling 521, amendment J). DuckDB's
    variance is tested: its NULL and NaN cases are written by hand (ruling 576)."""
    report = report_of(KEPT, name)
    [post] = report.ensures
    assert post.proved and post.robust
    proved_on = {
        **dict.fromkeys(("s", "a"), ("duckdb", "polars", "spark")),
        **dict.fromkeys(("sd", "var"), ("polars", "spark")),
    }
    assert post.robust_on == proved_on.get(name, ())


@pytest.mark.parametrize(("name", "caps"), [("s", [CAP]), ("a", [CAP]), ("a", [])])
def test_a_sum_of_values_away_from_zero_is_away_from_zero(name, caps):
    """In every order a sum is at least its smallest value (`TreeSum.bound`), and an average
    of values at least 2⁻⁹⁰⁰ can't underflow (`TreeSum.avg_away`). Without a row cap the
    reference's own analysis knows only that a sum is at least 0."""
    report = sv.verify(
        SUMS.select("g", v=SUMS[name]),
        requires={"t": [_.x.between(0.01, 1e6), *caps]},
        ensures=["v > 0"],
        counterexamples=0,
    )
    [post] = report.ensures
    assert post.proved and post.robust
    assert post.robust_on == ("duckdb", "polars", "spark")


D = ibis.table({"g": "!int64", "x": "!float64", "d": "!decimal(10, 2)"}, name="t")
ALL = ("duckdb", "polars", "spark")
# The mean, and the engines where its error bound and its sign are theorems. The cast's own
# error of 0 is not proved, so neither is the sign of its values.
MEANS = {
    "cast decimal": (lambda t: t.d.cast("float64").mean(), (), ()),
    "filter by ln": (lambda t: t.x.mean(where=t.x.ln() > 1), (), ALL),
    "plain": (lambda t: t.x.mean(), ALL, ALL),
}


@pytest.mark.parametrize("name", MEANS)
def test_a_bound_that_is_not_proved_names_no_engine(name):
    """`v <= 101` rests on the mean's error bound, and `v >= 0` on its sign alone (#5233)."""
    value, bounded, signed = MEANS[name]
    report = sv.verify(
        D.group_by("g").aggregate(v=value(D)),
        requires={"t": [_.x.between(1, 100), _.d.between(1, 100), CAP]},
        ensures=["v IS NULL OR v <= 101", "v IS NULL OR v >= 0"],
        counterexamples=0,
    )
    bound, sign = report.ensures
    assert bound.proved and bound.robust and bound.robust_on == bounded
    assert sign.proved and sign.robust and sign.robust_on == signed


COLS = {"k": "int64", "ts": "int64", "x": "float64", "y": "float64"}
FIRST = "(SELECT x, y, row_number() OVER (PARTITION BY k ORDER BY ts) AS rn FROM t)"


@pytest.mark.parametrize(
    ("query", "engines"),
    [
        (f"SELECT sum(x) AS s FROM {FIRST} WHERE rn = 1", ALL),
        (f"SELECT sum(x) AS s FROM {FIRST} WHERE rn = 1 AND x > 1", ALL),
        (f"SELECT sum(x * y) AS s FROM {FIRST} WHERE rn = 1", ()),
        # `z` takes its range from the engine's own steps, and `x` from `z`.
        ("SELECT sum(x) AS s FROM (SELECT x, abs(ln(y)) AS z FROM u) WHERE x = z", ()),
        ("SELECT sum(v) AS s FROM (SELECT k, sum(x) AS v FROM t GROUP BY k)", ALL),
    ],
)
def test_a_sum_keeps_its_sign_whichever_rows_are_kept(query, engines):
    """The sign needs each value's alone (#5255, ruling 521, amendment X). A computed value's
    sign behind such a filter rests on the engine's own steps."""
    report = sv.verify(
        query,
        tables={t: COLS for t in ("t", "u")},
        requires={"t": ["x >= 0 AND x <= 100 AND y >= 0"], "u": ["y >= 1 AND y <= 100"]},
        ensures=["s IS NULL OR s >= 0"],
        counterexamples=0,
    )
    [post] = report.ensures
    assert post.proved and post.robust_on == engines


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
