"""A decision on a double an engine rounds (#568): an aggregate's own sort keys and
`DISTINCT` refuse the route, and a rerun that must reproduce refuses every such plan.

`s` is `SUM(x)` per group, whose exact values are 1, 0.5 and 1. DuckDB and Polars add
`1e16 + 1 - 1e16` to 0, so ordered by their sums group 1 comes first, and three sums are
distinct where two are."""

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import routes
from sverify.errors import RouteError
from sverify.observation import PLAN_BOUND

T = ibis.table({"g": "!int64", "x": "!float64"}, name="t")
SUMS = T.group_by("g").aggregate(s=_.x.sum(), n=_.count())
NAMED = SUMS.mutate(name=SUMS.g.cast("string"))
REQUIRES = {"t": [_.x.between(-1e17, 1e17), sv.max_rows(1000)]}
ROWS = [(1, 1e16), (1, 1.0), (1, -1e16), (2, 1e16), (2, -1e16), (2, 0.5), (3, 1.0)]

MEASURES = {
    "first": lambda s, key: s.g.first(order_by=[s[key], s.g]),
    "last": lambda s, key: s.g.last(order_by=[s[key], s.g]),
    "collect": lambda s, key: s.g.collect(order_by=[s[key], s.g]),
    "group_concat": lambda s, key: s.name.group_concat(",", order_by=[s[key], s.g]),
    "count distinct": lambda s, key: s[key].nunique(),
}
EXACT = {
    "first": 3,
    "last": 2,
    "collect": [3, 1, 2],
    "group_concat": "3,1,2",
    "count distinct": 2,
}


def connection():
    con = sv.connect()
    schema = pa.schema([pa.field("g", pa.int64(), False), pa.field("x", pa.float64(), False)])
    con.put("t", pa.table({"g": [g for g, _x in ROWS], "x": [x for _g, x in ROWS]}, schema=schema))
    return con


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("name", MEASURES)
def test_a_measure_that_decides_on_a_double_sum_is_refused(name, engine):
    pytest.importorskip(f"sverify_{engine}")
    report = sv.verify(NAMED.aggregate(v=MEASURES[name](NAMED, "s")), requires=REQUIRES)
    route = routes.choose(report, engine)
    assert route.refused and "sort on a double" in route.why


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("name", MEASURES)
def test_a_measure_that_decides_on_a_count_runs_beside_a_double_sum(name, engine):
    pytest.importorskip(engine)
    query = NAMED.aggregate(v=MEASURES[name](NAMED, "n"), total=NAMED.s.max())
    out = sv.verify(query, requires=REQUIRES).run(connection(), engine)
    assert out.column("v").to_pylist() == [EXACT[name]]


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("measure", ["SUM(DISTINCT s)", "AVG(DISTINCT s)", "COUNT(DISTINCT s)"])
def test_a_distinct_measure_of_a_double_sum_is_refused(measure, engine):
    """Two sums that are one value count twice where the engine rounds them apart."""
    pytest.importorskip(f"sverify_{engine}")
    sql = f"SELECT {measure} AS v FROM (SELECT g, SUM(x) AS s FROM t GROUP BY g)"
    report = sv.verify(sql, tables={"t": T}, requires=REQUIRES)
    route = routes.choose(report, engine)
    assert route.refused and "sort on a double" in route.why


FRACTIONS = [(1, 0.7), (1, 0.2), (1, 0.1), (2, 0.1), (2, 0.2), (2, 0.3), (3, 0.6)]


@pytest.mark.parametrize(
    "query",
    [
        SUMS.aggregate(v=SUMS.s.mode()),
        SUMS.select("g", v=SUMS.s % 1.0),
        SUMS.aggregate(v=(SUMS.s % 1.0).max()),
    ],
    ids=["mode", "remainder", "largest remainder"],
)
def test_a_value_that_jumps_in_a_double_sum_is_refused(query):
    """`MODE` counts equal sums, and 0.1 + 0.2 + 0.3 is not 0.6 on DuckDB; a sum just below
    1.0 has the remainder 0.9999999999999999, where the exact one has 0.0."""
    report = sv.verify(query, requires={"t": [_.x.between(0, 1), sv.max_rows(1000)]})
    assert report.verdict == sv.Verdict.PROVED
    route = routes.choose(report, "duckdb")
    assert route.refused and "rounds, casts or compares" in route.why


def test_a_remainder_of_exact_doubles_runs():
    con = sv.connect()
    con.put("t", pa.table({"g": [g for g, _x in FRACTIONS], "x": [x for _g, x in FRACTIONS]}))
    t = con.table("t")
    requires = {"t": [_.x.between(0, 1), sv.max_rows(1000)]}
    query = t.aggregate(v=(t.x % 0.25).max(), a=t.x.atan2(1.0).max(), m=t.x.mode())
    out = sv.verify(query, requires=requires).run(con, "duckdb")
    assert out.column("v").to_pylist() == [max(x % 0.25 for _g, x in FRACTIONS)]


def test_a_window_that_skips_nulls_reads_no_rounded_value():
    """`IGNORE NULLS` tests a sum for NULL, which every order of additions answers alike."""
    sql = (
        "SELECT g, FIRST_VALUE(s IGNORE NULLS) OVER (ORDER BY g) AS v "
        "FROM (SELECT g, SUM(x) AS s FROM t GROUP BY g)"
    )
    report = sv.verify(sql, tables={"t": T}, requires=REQUIRES)
    assert report.run(connection(), "duckdb").num_rows == 3


DECISIONS = {
    "rank": lambda s: s.select("g", k=ibis.row_number().over(order_by=[s.s, s.g])),
    "lag": lambda s: s.select("g", k=s.g.lag().over(order_by=[s.s, s.g])),
    "limit": lambda s: s.order_by(["s", "g"]).limit(1).select("g"),
    "group by": lambda s: s.group_by("s").aggregate(k=_.count()).select("k"),
    "first": lambda s: s.aggregate(v=s.g.first(order_by=[s.s, s.g])),
    "count distinct": lambda s: s.aggregate(v=s.s.nunique()),
    "distinct": lambda s: s.select("s").distinct().aggregate(k=_.count()),
    "case": lambda s: s.select("g", k=ibis.cases((s.s > 0.75, 1), else_=0)),
    "partition": lambda s: s.select("g", k=s.g.max().over(group_by=s.s)),
    "filter on a computed sum": lambda s: s.filter(s.s * 2 > 1.5).select("g"),
}


def join_on_the_sum(s):
    other = s.select(h="g", z="s").view()
    return s.join(other, s.s == other.z).select("g", "h")


DECISIONS["join"] = join_on_the_sum


@pytest.mark.parametrize("lenses", [PLAN_BOUND, sv.equivalent()], ids=["sink", "equivalent"])
@pytest.mark.parametrize("name", DECISIONS)
def test_a_native_rerun_refuses_a_decision_on_a_double_sum(name, lenses):
    """Under DuckDB's own semantics its rounded sum decides, so the plan runs; another
    run may round otherwise, whether or not a double is in the output."""
    report = sv.verify(DECISIONS[name](SUMS), requires=REQUIRES, semantics="duckdb")
    assert report.run(connection(), "duckdb").num_rows
    assert any(
        "keep, order or number other rows" in p
        for p in routes.reproducibility(report, "duckdb", lenses)[0]
    )
    with pytest.raises(RouteError, match="rerun must give the same result"):
        report.run(connection(), "duckdb", reproducible=lenses)


def test_a_native_rerun_keeps_a_rank_by_a_count():
    ranked = SUMS.select("g", "s", k=ibis.row_number().over(order_by=[SUMS.n, SUMS.g]))
    report = sv.verify(ranked, requires=REQUIRES, semantics="duckdb")
    assert report.run(connection(), "duckdb", reproducible=PLAN_BOUND).num_rows == 3


@pytest.mark.parametrize("name", ["rank", "having"])
def test_an_unverified_rerun_refuses_a_decision_on_a_double_sum(name):
    query = SUMS.filter(_.s > 0.75).select("g") if name == "having" else DECISIONS[name](SUMS)
    report = sv.verify(query, requires=REQUIRES, ensures=[_.g > 100])
    assert report.verdict == sv.Verdict.UNPROVED
    with pytest.raises(RouteError, match="rerun must give the same result"):
        report.run(connection(), "duckdb", unverified=True, reproducible=PLAN_BOUND)


def test_a_native_rerun_keeps_a_having_its_margin_check_covers():
    """The run checks that no group's sum is within its bound of the threshold, so
    every run keeps the same groups."""
    report = sv.verify(SUMS.filter(_.s < 100).select("g"), requires=REQUIRES, semantics="duckdb")
    assert report._margin_checks
    out = report.run(connection(), "duckdb", reproducible=PLAN_BOUND)
    assert sorted(out.column("g").to_pylist()) == [1, 2, 3]
