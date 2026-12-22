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
REQUIRES = {"t": [_.x.between(-1e17, 1e17), sv.max_rows(1000)]}
ROWS = [(1, 1e16), (1, 1.0), (1, -1e16), (2, 1e16), (2, -1e16), (2, 0.5), (3, 1.0)]

MEASURES = {
    "first": lambda s, key: s.g.first(order_by=[s[key], s.g]),
    "last": lambda s, key: s.g.last(order_by=[s[key], s.g]),
    "collect": lambda s, key: s.g.collect(order_by=[s[key], s.g]),
    "count distinct": lambda s, key: s[key].nunique(),
}
EXACT = {"first": 3, "last": 2, "collect": [3, 1, 2], "count distinct": 2}


def connection():
    con = sv.connect()
    schema = pa.schema([pa.field("g", pa.int64(), False), pa.field("x", pa.float64(), False)])
    con.put("t", pa.table({"g": [g for g, _x in ROWS], "x": [x for _g, x in ROWS]}, schema=schema))
    return con


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("name", MEASURES)
def test_a_measure_that_decides_on_a_double_sum_is_refused(name, engine):
    pytest.importorskip(engine)
    report = sv.verify(SUMS.aggregate(v=MEASURES[name](SUMS, "s")), requires=REQUIRES)
    with pytest.raises(RouteError, match="sort on a double"):
        report.run(connection(), engine)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("name", MEASURES)
def test_a_measure_that_decides_on_a_count_runs_beside_a_double_sum(name, engine):
    pytest.importorskip(engine)
    query = SUMS.aggregate(v=MEASURES[name](SUMS, "n"), total=SUMS.s.max())
    out = sv.verify(query, requires=REQUIRES).run(connection(), engine)
    assert out.column("v").to_pylist() == [EXACT[name]]


DECISIONS = {
    "rank": lambda s: s.select("g", k=ibis.row_number().over(order_by=[s.s, s.g])),
    "lag": lambda s: s.select("g", k=s.g.lag().over(order_by=[s.s, s.g])),
    "limit": lambda s: s.order_by(["s", "g"]).limit(1).select("g"),
    "group by": lambda s: s.group_by("s").aggregate(k=_.count()).select("k"),
    "first": lambda s: s.aggregate(v=s.g.first(order_by=[s.s, s.g])),
}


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
