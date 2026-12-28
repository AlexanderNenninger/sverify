"""Window functions: Lean's semantics agree with DuckDB (also in Lean's row
order), contracts see through
LAG/LEAD/ROW_NUMBER, and ties in the window order are refused. Ranks, NTILE
(the SQL standard's), frames over rows and over the sort key's values, and
aggregates over them agree with DuckDB too, on tables with ties and NULL keys
where the result does not depend on the order of ties."""

import decimal
import json
import subprocess
from collections.abc import Callable

import ibis
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED
from sverify._lean_eval import inline_tables, lean_rows, lean_values
from sverify.engine import connect, run_plan, substrait_json, written_plan
from sverify.errors import NotIncrementalError
from sverify.ibis_substrait import to_substrait
from sverify.incremental import IncrementalView
from sverify.io import from_frame
from sverify.testing import canonical, duckdb_ibis, duckdb_rows, duckdb_sql

SCHEMA = ibis.schema({"s": "int64", "t": "int64", "v": "int64"})

#: Window queries over `r(s, t, v)`; (s, t) is a key of every test table, so
#: each ORDER BY is total within its partition and the result is determined.
QUERIES = [
    "SELECT s, t, v, LAG(v) OVER (PARTITION BY s ORDER BY t) AS w FROM r",
    "SELECT s, t, LEAD(v, 2, -1) OVER (PARTITION BY s ORDER BY t DESC) AS w FROM r",
    "SELECT s, t, ROW_NUMBER() OVER (ORDER BY s, t NULLS FIRST) AS w FROM r",
    "SELECT t, LAG(t, 0) OVER (PARTITION BY s ORDER BY t DESC NULLS LAST) AS w FROM r",
    "SELECT s, t, LEAD(t) OVER (PARTITION BY s ORDER BY t) - t AS gap,"
    " ROW_NUMBER() OVER (PARTITION BY s ORDER BY t) AS rn FROM r WHERE v IS NOT NULL",
]


keyed_tables = st.lists(
    st.tuples(
        st.one_of(st.none(), st.integers(0, 2)),
        st.one_of(st.none(), st.integers(0, 6)),
        st.one_of(st.none(), st.integers(-5, 5)),
    ),
    max_size=10,
    unique_by=lambda r: (r[0], r[1]),
)


@pytest.mark.parametrize("sql", QUERIES)
@settings(
    max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(rows=keyed_tables)
def test_lean_semantics_match_duckdb(sql, rows):
    con = connect()
    con.create("r", SCHEMA, rows)
    expected = [tuple(r.values()) for r in duckdb_sql(con, sql).to_pylist()]
    plan = inline_tables(json.loads(substrait_json(con, sql, semantics="duckdb")), {"r": rows})
    lean = lean_rows(json.dumps(plan))
    assert canonical(lean) == canonical(expected)
    assert duckdb_rows(json.dumps(plan)) == lean


readings = ibis.table({"sensor": "int64", "ts": "timestamp", "value": "float64"}, name="readings")
#: `ts - prev_ts` fits in 64 bits for timestamps since 1970 (#202).
SINCE_1970 = _.ts >= ibis.timestamp("1970-01-01 00:00:00")
KEYED = {"readings": [sv.unique("sensor", "ts"), _.sensor.notnull(), _.ts.notnull(), SINCE_1970]}


def with_neighbours(r):
    valid = r.filter(r.value.notnull() & (r.value > 0))
    w = ibis.window(group_by=valid.sensor, order_by=valid.ts)
    return valid.select(
        valid.sensor,
        valid.ts,
        valid.value,
        prev_ts=valid.ts.lag().over(w),
        prev=valid.value.lag().over(w),
        next_ts=valid.ts.lead().over(w),
        rn=ibis.row_number().over(w),
    )


def test_window_postconditions_are_proved():
    report = sv.verify(
        with_neighbours(readings),
        requires=KEYED,
        ensures=[
            _.rn >= 0,
            _.prev.isnull() | (_.prev > 0),
            _.prev_ts.isnull() | (_.prev_ts <= _.ts),
            _.next_ts.isnull() | (_.next_ts >= _.ts),
            sv.unique("sensor", "ts"),
        ],
    )
    assert report.verdict == sv.Verdict.PROVED, str(report)
    assert report.deterministic
    assert str(report.facts["rn"]) == "an integer ≥ 0"
    assert str(report.facts["prev"]) == "a double > 0.0 or NULL"


def test_lag_is_null_on_the_first_row():
    report = sv.verify(with_neighbours(readings), requires=KEYED, ensures=[_.prev > 0])
    assert report.unproved[0].value == "TRUE or NULL"


@pytest.mark.slow
def test_ties_in_the_window_order_hold_for_every_order():
    """Without a key on (sensor, ts), two readings may share a timestamp and
    the engine picks which one is LAG's. A postcondition that holds for
    every order is proved (D24), one that needs the key is not, and the
    report names the window."""
    report = sv.verify(
        with_neighbours(readings),
        requires={"readings": [_.sensor.notnull(), _.ts.notnull()]},
        ensures=[_.rn >= 0, sv.unique("sensor", "ts")],
    )
    assert not report.deterministic
    rn, key = report.ensures
    assert rn.proved
    assert not key.proved and key.value == "not shown to be a key"
    assert [p.op for p in report._tie_places] == ["window"]
    assert "with no key among those columns" in report._tie_places[0].what


#: A union has no key, so its rows may tie in any window order (#471).
UNION = "(SELECT s, t, v FROM r UNION ALL SELECT s, t, v FROM r)"


@pytest.mark.parametrize(
    "window",
    [
        "RANK() OVER (PARTITION BY s ORDER BY t)",
        "DENSE_RANK() OVER (ORDER BY t DESC)",
        "MAX(v) OVER (PARTITION BY s)",
        "AVG(v) OVER (PARTITION BY s)",
        # The default frame with an ORDER BY is RANGE: peers share it.
        "SUM(v) OVER (PARTITION BY s ORDER BY t)",
        "MIN(v) OVER (ORDER BY t RANGE BETWEEN 1 PRECEDING AND 1 FOLLOWING)",
    ],
)
def test_tie_free_windows_need_no_key(window):
    """Ranks, and order-free aggregates over the whole partition or a RANGE
    frame, give the same rows however ties are broken (`window_tieFree`), so
    a window over a union is determined, and its bounds are proved."""
    r = ibis.table(SCHEMA, name="r")
    sql = f"SELECT s, t, {window} AS w FROM {UNION}"
    report = sv.verify(sql, tables={"r": r}, on_inferred="off", counterexamples=0)
    assert report.deterministic, str(report)
    # A double AVG's zero is open at the exact level only (ruling 411).
    assert report._tie_free and all(t.kind == "zero" for t in report._tie_places)


def test_a_rank_over_a_union_is_at_least_one():
    """The issue's example: a rank over a union, which has no key, is at least one."""
    r = ibis.table(SCHEMA, name="r")
    sql = f"SELECT t, RANK() OVER (ORDER BY t) AS w FROM {UNION}"
    report = sv.verify(sql, tables={"r": r}, ensures=[_.w >= 1], on_inferred="off")
    assert report.ensures[0].proved, str(report)
    assert report.deterministic


def test_a_rows_frame_still_depends_on_ties():
    r = ibis.table(SCHEMA, name="r")
    sql = (
        f"SELECT s, t, SUM(v) OVER (ORDER BY t ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS w"
        f" FROM {UNION}"
    )
    report = sv.verify(sql, tables={"r": r}, on_inferred="off", counterexamples=0)
    assert not report.deterministic
    assert [p.op for p in report._tie_places] == ["window"]


def test_a_key_on_the_order_column_alone_suffices():
    report = sv.verify(
        with_neighbours(readings), requires={"readings": [sv.unique("ts")]}, ensures=[_.rn >= 0]
    )
    assert report.verdict == sv.Verdict.PROVED


def test_strict_order_under_a_key():
    """With a key on (sensor, ts), the previous reading is strictly earlier
    and the gap is positive, also through a computed column."""

    @sv.transform(
        requires=KEYED,
        ensures=[
            _.prev_ts.isnull() | (_.prev_ts < _.ts),
            _.next_ts.isnull() | (_.next_ts > _.ts),
            _.gap.isnull() | (_.gap > ibis.interval(seconds=0)),
        ],
    )
    def gaps(readings):
        n = with_neighbours(readings)
        return n.mutate(gap=n.ts - n.prev_ts)

    gaps(readings)
    report = gaps.report
    assert report is not None and report.verdict == sv.Verdict.PROVED, str(report)
    assert (
        str(report.facts["gap"])
        == "an interval in [0:00:00.000001, 2932896 days, 23:59:59.999999] or NULL"
    )


@pytest.mark.slow
def test_strict_order_needs_an_offset():
    """`LAG(ts, 0)` is the row itself, and one microsecond is all a key gives."""
    w = ibis.window(group_by=readings.sensor, order_by=readings.ts)
    e = readings.mutate(
        same=readings.ts.lag(0).over(w), gap=readings.ts - readings.ts.lag().over(w)
    )
    report = sv.verify(
        e,
        requires=KEYED,
        ensures=[_.same < _.ts, _.gap.isnull() | (_.gap >= ibis.interval(seconds=1))],
    )
    assert [c.proved for c in report.ensures] == [False, False]


def test_windows_are_not_incremental():
    con = connect()
    con.create("readings", readings.schema(), [])
    with pytest.raises(NotIncrementalError):
        IncrementalView(con, ibis.to_sql(with_neighbours(readings), dialect="duckdb"), "v")


# --------------------------------------------------------------------------
# Ranks, NTILE, frames (`Window.lean`): any table, ties and NULL keys included

#: These depend on the sort keys' values only (ties are peers, RANGE frames
#: are conditions on the key), or on the whole partition: determined
#: whatever the order of ties.
TIE_FREE_QUERIES = [
    "SELECT s, t, RANK() OVER (PARTITION BY s ORDER BY t) AS a,"
    " DENSE_RANK() OVER (PARTITION BY s ORDER BY t DESC NULLS FIRST) AS b,"
    " PERCENT_RANK() OVER (PARTITION BY s ORDER BY t) AS c,"
    " CUME_DIST() OVER (ORDER BY t NULLS FIRST) AS d FROM r",
    "SELECT s, t, SUM(v) OVER (PARTITION BY s ORDER BY t) AS a,"
    " COUNT(v) OVER (PARTITION BY s) AS b, MAX(v) OVER (ORDER BY t DESC) AS c FROM r",
    "SELECT s, t, COUNT(*) OVER (ORDER BY t DESC RANGE BETWEEN CURRENT ROW AND CURRENT ROW) AS b,"
    " MAX(v) OVER (ORDER BY t RANGE BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING) AS c FROM r",
]
#: These follow the rows' order: determined where (s, t) is a key.
ORDERED_QUERIES = [
    "SELECT s, t, NTILE(3) OVER (PARTITION BY s ORDER BY t) AS a,"
    " NTILE(5) OVER (ORDER BY s, t) AS b FROM r",
    "SELECT s, t, SUM(v) OVER (PARTITION BY s ORDER BY t ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING)"
    " AS a, FIRST_VALUE(v) OVER (PARTITION BY s ORDER BY t ROWS 2 PRECEDING) AS b,"
    " LAST_VALUE(v) OVER (PARTITION BY s ORDER BY t) AS c,"
    " NTH_VALUE(v, 2) OVER (ORDER BY s, t ROWS BETWEEN UNBOUNDED PRECEDING AND 1 FOLLOWING) AS d,"
    " COUNT(v) OVER (ORDER BY s, t ROWS BETWEEN 2 FOLLOWING AND 3 FOLLOWING) AS e FROM r",
]

any_tables = st.lists(
    st.tuples(
        st.one_of(st.none(), st.integers(0, 2)),
        st.one_of(st.none(), st.integers(0, 6)),
        st.one_of(st.none(), st.integers(-5, 5)),
    ),
    max_size=10,
)


def lean_and_duckdb(sql: str, rows: list[tuple]) -> tuple[list, list]:
    con = connect()
    con.create("r", SCHEMA, rows)
    out = duckdb_sql(con, sql)
    expected = [
        tuple((round(v, 6) if v != 0 else 0.0) if isinstance(v, float) else v for v in r.values())
        for r in out.to_pylist()
    ]
    plan = inline_tables(json.loads(substrait_json(con, sql, semantics="duckdb")), {"r": rows})
    return lean_values(json.dumps(plan)), expected


@pytest.mark.parametrize("sql", TIE_FREE_QUERIES)
@settings(max_examples=30, deadline=None)
@given(rows=any_tables)
def test_tie_free_windows_match_duckdb(sql, rows):
    lean, expected = lean_and_duckdb(sql, rows)
    assert canonical(lean) == canonical(expected)


@pytest.mark.parametrize("sql", ORDERED_QUERIES)
@settings(max_examples=30, deadline=None)
@given(rows=keyed_tables)
def test_ordered_windows_match_duckdb(sql, rows):
    lean, expected = lean_and_duckdb(sql, rows)
    assert canonical(lean) == canonical(expected)


def test_ntile_is_the_sql_standards():
    """NTILE deals the rows out as the SQL standard says (`ntileOf`), as
    DuckDB does: the first `n % k` buckets hold one row more, so 6 rows in 4
    tiles are 1 1 2 2 3 4."""
    sql = "SELECT t, NTILE(4) OVER (ORDER BY t) AS n FROM r"
    rows = [(0, t, 0) for t in range(6)]
    lean, expected = lean_and_duckdb(sql, rows)
    assert sorted(lean) == sorted(expected) == [(0, 1), (1, 1), (2, 2), (3, 2), (4, 3), (5, 4)]
    lean, _ = lean_and_duckdb(sql, rows[:2])
    assert sorted(lean) == [(0, 1), (1, 2)]


@pytest.mark.parametrize(("n", "k"), [(10, 4), (7, 3), (3, 5), (12, 5), (1, 1)])
def test_ntile_on_every_engine(n, k):
    """Lean's written plan: DuckDB and Spark write NTILE natively, Polars deals
    the buckets itself."""
    con = connect()
    t = ibis.table({"t": "int64"}, name="w")
    con.create("w", t.schema(), [(i,) for i in range(n)])
    expr = t.select("t", b=ibis.ntile(k).over(order_by=t.t)).order_by("t")
    plan = json.dumps(to_substrait(expr))
    q, r = divmod(n, k)
    # Ibis's ntile counts buckets from 0.
    expected = [(i, i // (q + 1) if i < r * (q + 1) else (i - r * (q + 1)) // q + r)
                for i in range(n)]  # fmt: skip
    rows = [(i,) for i in range(n)]
    assert sorted(lean_values(json.dumps(inline_tables(json.loads(plan), {"w": rows})))) == expected
    written = written_plan(plan)
    for engine in ("duckdb", "polars"):
        got = sorted(tuple(r.values()) for r in run_plan(con, written, engine).to_pylist())
        assert got == expected, engine


def test_window_sums_may_wrap():
    """An integer SUM over a frame may leave 64 bits (`Issue.sumWraps`), where
    the reference raises. `verify` assumes it does not and the job checks it
    on the data; without inference it is an error."""
    query = "SELECT s, SUM(v) OVER (PARTITION BY s) AS w FROM r"
    report = sv.verify(query, tables={"r": SCHEMA})
    assert "SUM overflow" in [i.kind for i in report.assumed]
    strict = sv.verify(query, tables={"r": SCHEMA}, on_inferred="off")
    assert "SUM overflow" in [i.kind for i in strict.errors]
    assert strict.verdict == sv.Verdict.UNPROVED


@pytest.mark.parametrize("fn", ["sum", "mean", "std", "var"])
def test_a_window_sum_of_both_infinities_is_a_domain_error(fn):
    """A frame holding `+inf` and `-inf` would sum to NaN, which no operation
    creates (#257): reported as for a grouped SUM, and ruled out by bounds.
    A variance's deviations are NaN for one infinity already."""
    r = ibis.table({"s": "int64", "x": "float64"}, name="r")
    w = ibis.window(group_by="s", order_by="x")
    expr = r.select("s", w=getattr(r.x, fn)().over(w))
    report = sv.verify(expr)
    assert "domain error" in [i.kind for i in report.errors]
    assert report.verdict == sv.Verdict.UNPROVED
    bounded = sv.verify(expr, requires={"r": [_.x < 1e300, _.x > -1e300]})
    assert "domain error" not in [i.kind for i in bounded.issues]


R = ibis.table(SCHEMA, name="r")
#: RANGE frames with offsets, written by sverify's Ibis producer.
RANGE_EXPRS = [
    R.select(
        "s",
        "t",
        a=R.v.sum().over(ibis.range_window(group_by="s", order_by="t", preceding=2, following=1)),
        b=R.v.count().over(ibis.range_window(order_by=ibis.desc("t"), preceding=1, following=0)),
        c=R.v.max().over(ibis.range_window(order_by="t", preceding=0, following=3)),
    ),
]


@pytest.mark.parametrize("i", range(len(RANGE_EXPRS)))
@settings(max_examples=30, deadline=None)
@given(rows=any_tables)
def test_range_frames_match_duckdb(i, rows):
    expr = RANGE_EXPRS[i]
    con = connect()
    con.create("r", SCHEMA, rows)
    expected = [tuple(r.values()) for r in duckdb_ibis(con, expr).to_pylist()]
    lean = lean_values(json.dumps(inline_tables(to_substrait(expr), {"r": rows})))
    assert canonical(lean) == canonical(expected)


def test_sql_range_offsets_are_the_sort_keys_distance():
    """A RANGE frame with an offset holds the rows whose sort key is within
    it (DataFusion's SQL producer dropped such offsets; the lift writes them)."""
    sql = (
        "SELECT t, COUNT(*) OVER (ORDER BY t RANGE BETWEEN 1 PRECEDING AND CURRENT ROW) AS b FROM r"
    )
    rows = [(0, t, 0) for t in (1, 2, 4, 5, 7)] + [(1, 2, 0)]
    lean, expected = lean_and_duckdb(sql, rows)
    assert sorted(lean) == sorted(expected) == [(1, 1), (2, 3), (2, 3), (4, 1), (5, 2), (7, 1)]


# --------------------------------------------------------------------------
# Rolling means, MIN over a sliding frame, a window sum of an expression (#506)

W = ibis.table(
    ibis.schema({"s": "int64", "k": "int64", "ts": "timestamp", "v": "float64", "q": "int64"}),
    name="w",
)
#: Ibis expressions the checker used to refuse: frames not from UNBOUNDED
#: PRECEDING with an AVG or MIN, and an aggregate of an expression.
SLIDING_EXPRS = [
    W.select("k", m=W.v.mean().over(ibis.window(order_by="ts", preceding=2, following=0))),
    W.select(
        "k",
        m=W.v.mean().over(
            ibis.range_window(order_by="ts", preceding=ibis.interval(minutes=5), following=0)
        ),
    ),
    W.select("k", a=W.q.min().over(ibis.window(order_by="ts", preceding=1, following=1))),
    W.select("k", "s", a=(W.q * 2).sum().over(group_by="s")),
    # `varOf` over a frame (#54), of a sample and of a population.
    W.select("k", d=W.v.std().over(ibis.window(order_by="ts", preceding=3, following=0))),
    W.select("k", "s", v=W.v.var(how="pop").over(group_by="s"), d=W.q.std().over(group_by="s")),
]

#: Distinct timestamps, `k` minutes in (the ROWS frames follow their order), doubles that
#: are halves (their sums are exact), and NULLs.
sliding_tables = st.lists(
    st.tuples(
        st.one_of(st.none(), st.integers(0, 2)),
        st.integers(0, 30),
        st.one_of(st.none(), st.integers(-8, 8).map(lambda k: k / 2)),
        st.one_of(st.none(), st.integers(-5, 5)),
    ),
    max_size=10,
    unique_by=lambda r: r[1],
)


def _rounded(rows: list[dict]) -> list[tuple]:
    return [
        tuple(round(v, 6) + 0.0 if isinstance(v, float) else v for v in r.values()) for r in rows
    ]


@pytest.mark.parametrize("i", range(len(SLIDING_EXPRS)))
@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(rows=sliding_tables)
def test_sliding_frames_and_expressions_match_duckdb(i, rows):
    """Lean's values, DuckDB running Ibis's own SQL, and DuckDB running the
    plan Lean writes agree (#506)."""
    from datetime import datetime, timedelta

    rows = [(s, m, datetime(2026, 1, 1) + timedelta(minutes=m), v, q) for s, m, v, q in rows]
    expr = SLIDING_EXPRS[i]
    con = connect()
    con.create("w", W.schema(), rows)
    expected = _rounded(duckdb_ibis(con, expr).to_pylist())
    plan = to_substrait(expr)
    lean = lean_values(json.dumps(inline_tables(json.loads(json.dumps(plan)), {"w": rows})))
    assert canonical(lean) == canonical(expected)
    written = written_plan(json.dumps(plan))
    got = _rounded(run_plan(con, written, "duckdb").to_pylist())
    assert canonical(got) == canonical(expected)


def test_negative_ibis_offsets_count_the_other_way():
    """Ibis's `following=-1` is `1 PRECEDING`: the producer writes it so,
    where Ibis's own SQL writes `-1 FOLLOWING`, which DuckDB refuses
    (docs/upstream/bugs/IB-4.json)."""
    w = ibis.window(group_by="s", order_by="t", preceding=3, following=-1)
    expr = R.select("s", "t", a=R.v.sum().over(w))
    rows = [(0, t, t * 2) for t in range(6)] + [(1, 0, 5), (1, 1, None)]
    con = connect()
    con.create("r", SCHEMA, rows)
    # D74 row 20 (ruling 467, amendment A): Ibis on DuckDB raises on it.
    with pytest.raises(Exception, match="FOLLOWING expression cannot be negative"):
        duckdb_ibis(con, expr)
    sql = (
        "SELECT s, t, SUM(v) OVER (PARTITION BY s ORDER BY t "
        "ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING) AS a FROM r"
    )
    expected = [tuple(r.values()) for r in duckdb_sql(con, sql).to_pylist()]
    plan = to_substrait(expr)
    lean = lean_rows(json.dumps(inline_tables(plan, {"r": rows})))
    assert canonical(lean) == canonical(expected)
    got = [
        tuple(r.values())
        for r in run_plan(con, written_plan(json.dumps(plan)), "duckdb").to_pylist()
    ]
    assert canonical(got) == canonical(expected)


def test_a_windowed_min_of_doubles_picks_a_member_of_a_class():
    """D45, amended for windows: a window's MIN over doubles may give either
    zero of a frame holding both, so its result is not determined exactly, and
    the report names the function; it is determined up to the class (D48).
    Over integers each class has one member."""
    t = ibis.table({"s": "int64", "t": "int64", "x": "float64", "n": "int64"}, name="r")
    w = ibis.window(group_by=t.s, order_by=t.t, preceding=2, following=0)
    keyed = {"r": [sv.unique("s", "t"), _.s.notnull(), _.t.notnull()]}
    doubles = sv.verify(t.select(t.s, t.t, lo=t.x.min().over(w)), requires=keyed)
    assert doubles.deterministic and not doubles._exact
    assert [(p.op, p.kind) for p in doubles._tie_places] == [("window", "class")]
    assert "keeps any member of a class of doubles" in doubles._tie_places[0].what
    ints = sv.verify(t.select(t.s, t.t, lo=t.n.min().over(w)), requires=keyed)
    assert ints.deterministic


G = ibis.table({"pk": "int64", "id": "int64", "s": "string"}, name="g")
TZ = ibis.table({"tk": "string", "time": "timestamp('UTC')", "bid": "int64"}, name="z")


@settings(max_examples=25, deadline=None)
@given(
    rows=st.lists(
        st.tuples(
            st.integers(0, 2),
            st.integers(0, 8),
            st.one_of(st.none(), st.sampled_from(["a", "b|c", ""])),
        ),
        max_size=8,
        unique_by=lambda r: r[1],
    )
)
def test_group_concat_over_a_window_matches_duckdb(rows):
    """`group_concat(sep=).over(rows=(0, None))` (#1915): the frame's strings
    in the window's order (unique ids), NULLs skipped."""
    expr = G.mutate(t=G.s.group_concat(sep="|").over(group_by="pk", order_by="id", rows=(0, None)))
    con = connect()
    con.create("g", G.schema(), rows)
    expected = [tuple(r.values()) for r in duckdb_ibis(con, expr).to_pylist()]
    plan = to_substrait(expr)
    lean = lean_values(json.dumps(inline_tables(json.loads(json.dumps(plan)), {"g": rows})))
    assert canonical(lean) == canonical(expected)
    got = run_plan(con, written_plan(json.dumps(plan)), "duckdb").to_pylist()
    assert canonical([tuple(r.values()) for r in got]) == canonical(expected)


@settings(max_examples=25, deadline=None)
@given(
    rows=st.lists(
        st.tuples(
            st.sampled_from(["a", "b"]),
            st.integers(0, 40),
            st.one_of(st.none(), st.integers(-5, 5)),
        ),
        max_size=8,
    )
)
def test_range_frame_over_a_timestamp_with_time_zone_matches_duckdb(rows):
    """A RANGE frame with an interval offset over a `timestamptz` key (#1931)."""
    from datetime import UTC, datetime, timedelta

    rows = [(k, datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=s), b) for k, s, b in rows]
    expr = TZ.select(
        "tk", a=TZ.bid.sum().over(range=(-ibis.interval(seconds=10), 0), order_by=TZ.time)
    )
    con = connect()
    con.create("z", TZ.schema(), rows)
    expected = [tuple(r.values()) for r in duckdb_ibis(con, expr).to_pylist()]
    plan = to_substrait(expr)
    lean = lean_values(json.dumps(inline_tables(json.loads(json.dumps(plan)), {"z": rows})))
    assert canonical(lean) == canonical(expected)
    got = run_plan(con, written_plan(json.dumps(plan)), "duckdb").to_pylist()
    assert canonical([tuple(r.values()) for r in got]) == canonical(expected)


def test_a_bound_window_aggregate_reads_quoted_names_and_literals(monkeypatch):
    """#1608 item 5 binds a window aggregate that a guard repeats by rewriting
    the written SQL's text: a quote inside an identifier (a column named
    `it's`) or a string literal holding `) OVER (` must not shift what is read
    as a call. The rows are those of the unbound form (main's)."""
    import pyarrow as pa

    import sverify as sv
    from sverify.sql.core import _base

    t = ibis.table({"k": "int64", "it's": "int64", "s": "string"}, name="q")
    w = ibis.window(group_by="k", order_by="it's", preceding=None, following=0)
    q = t.select(
        "k",
        "it's",
        r=t["it's"].sum().over(w),
        p=t.s.lag(1, default=") OVER (").over(ibis.window(group_by="k", order_by="it's")),
    )
    report = sv.verify(q, requires={"q": [ibis._["it's"].between(0, 100)]})
    assert report.verdict != sv.Verdict.UNPROVED, str(report)
    con = sv.connect()
    con.put("q", pa.table({"k": [1, 1, 1, 2], "it's": [1, 2, 3, 5], "s": ["a", "b", "c", "d"]}))

    def rows() -> list[tuple]:
        return sorted(tuple(r.values()) for r in report.run(con, "duckdb").to_pylist())

    bound = rows()
    assert report.to_sql("duckdb").count("SUM(") == 1
    with monkeypatch.context() as m:
        m.setattr(
            _base._Writer,
            "bound_windows",
            lambda self, items, _m, _a, src, _o: self.select(items, src),
        )
        _base.forget_written()
        assert report.to_sql("duckdb").count("SUM(") > 1
        assert rows() == bound
    assert [r[2] for r in bound] == [1, 3, 6, 5]
    assert [r[3] for r in bound] == [") OVER (", "a", "b", ") OVER ("]


def test_window_calls_skip_quoted_text():
    """`_window_calls` reads a quote inside an identifier as a character and
    ignores parentheses inside string literals and identifiers."""
    from sverify.sql.core._base import _window_calls

    call = 'SUM(s."it\'s") OVER (PARTITION BY s."c1")'
    assert _window_calls(f"CASE WHEN {call} IS NULL THEN 0 ELSE {call} END") == [call, call]
    lag = 'LAG(s."c2", 1, \') OVER (\') OVER (ORDER BY s."c0")'
    assert _window_calls(lag) == [lag]
    assert _window_calls("'SUM(x) OVER (y)'") == []


FL = ibis.table({"a": "int64", "val": "int64", "ob": "int64"}, name="fl")


@pytest.mark.parametrize(
    "pick",
    [
        lambda c: c.first(order_by="ob"),
        lambda c: c.last(order_by="ob"),
        lambda c: c.first(order_by=ibis._.ob.desc()),
        lambda c: c.last(order_by=ibis._.ob.desc()),
    ],
    ids=["first_asc", "last_asc", "first_desc", "last_desc"],
)
@settings(max_examples=25, deadline=None)
@given(
    rows=st.lists(
        st.tuples(
            st.integers(-1, 2),
            st.one_of(st.none(), st.integers(0, 5)),
            st.integers(0, 12),
        ),
        max_size=8,
        unique_by=lambda r: r[2],
    )
)
def test_ordered_first_last_in_mutate_match_duckdb(pick, rows):
    """`first(order_by=)` and `last(order_by=)` over the whole table (#1913): Lean,
    Ibis's own SQL and the plan Lean writes agree (the order keys are unique)."""
    expr = FL.mutate(new=pick(FL.val))
    con = connect()
    con.create("fl", FL.schema(), rows)
    expected = duckdb_ibis(con, expr).to_pylist()
    plan = to_substrait(expr)
    lean = lean_values(json.dumps(inline_tables(json.loads(json.dumps(plan)), {"fl": rows})))
    assert canonical(lean) == canonical([tuple(r.values()) for r in expected])
    got = run_plan(con, written_plan(json.dumps(plan)), "duckdb").to_pylist()
    assert canonical([tuple(r.values()) for r in got]) == canonical(
        [tuple(r.values()) for r in expected]
    )


@pytest.mark.parametrize(
    ("invocation", "message"),
    [
        ("AGGREGATION_INVOCATION_DISTINCT", "DISTINCT window aggregates are not supported"),
        ("AGGREGATION_INVOCATION_BOGUS", "unsupported aggregate invocation"),
    ],
)
@pytest.mark.parametrize("fn", ["sum", "row_number"])
def test_a_window_function_over_distinct_values_is_refused(fn, invocation, message):
    """#4438: the reader rebuilt a window's measure without its invocation, so
    `SUM(DISTINCT v) OVER ()` was read as `SUM(v)` (4 on each of `[2, 2]`)."""
    t = ibis.table({"v": "int64"}, name="t")
    w = t.v.sum().over() if fn == "sum" else ibis.row_number().over(order_by=t.v)
    plan = json.loads(json.dumps(to_substrait(t.select(s=w))))

    def mark(node: object) -> int:
        if isinstance(node, dict):
            if "windowFunction" in node:
                node["windowFunction"]["invocation"] = invocation
                return 1
            return sum(mark(v) for v in node.values())
        return sum(mark(v) for v in node) if isinstance(node, list) else 0

    assert mark(plan) == 1
    with pytest.raises(subprocess.CalledProcessError) as err:
        lean_values(json.dumps(inline_tables(plan, {"t": [(2,), (2,)]})))
    assert message in err.value.stderr


def _cast_over_window(window: Callable[[ibis.Table], ibis.Value], to: str) -> dict:
    """One projection holding `CAST(window AS to)`, as other producers write it
    (Ibis puts the window in a projection of its own)."""
    t = ibis.table({"k": "int64", "d": "decimal(3,1)", "i": "int32"}, name="t")
    plan = json.loads(json.dumps(to_substrait(t.select(x=window(t).cast(to)))))
    root = plan["relations"][0]["root"]
    outer = root["input"]["project"]
    inner = outer["input"]["project"]
    cast = outer["expressions"][0]["cast"]
    cast["input"] = inner["expressions"][0]
    root["input"] = {
        "project": {
            "common": {"emit": {"outputMapping": [3]}},
            "input": inner["input"],
            "expressions": [{"cast": cast}],
        }
    }
    return plan


@pytest.mark.parametrize(
    ("window", "to", "expected"),
    [
        # W8: the cast read the AVG as its SUM's decimal(13, 1), and truncated
        # the quotient at scale 5 by one place.
        (lambda t: t.d.mean().over(), "int64", [(1,), (1,)]),
        # W32: a LAG of a read column had no kind, and its cast was refused.
        (lambda t: t.i.lag().over(order_by=t.k), "string", [(None,), ("7",)]),
        (lambda t: t.i.lag().over(order_by=t.k), "int64", [(None,), (7,)]),
    ],
)
def test_a_cast_over_a_window_reads_the_windows_result_kind(window, to, expected):
    """#4439: the kinds an expression over windows reads are the windows' own."""
    rows = [(1, decimal.Decimal("1.5"), 7), (2, decimal.Decimal("1.5"), 8)]
    plan = inline_tables(_cast_over_window(window, to), {"t": rows})
    assert sorted(lean_values(json.dumps(plan)), key=repr) == sorted(expected, key=repr)


def test_a_ranking_function_is_at_most_the_rows_of_its_input():
    # #4676: a declared row bound bounds ROW_NUMBER, so its cast to INT is
    # proved under `max_rows` below 2^31 and not without one.
    t = ibis.table({"k": "!int64"}, name="t")
    rn = ibis.row_number().over(order_by="k")
    keyed = [sv.unique("k")]
    capped = [*keyed, sv.max_rows(1000)]
    cast = t.mutate(rn=rn.cast("int32"))
    assert sv.verify(cast, requires={"t": capped}).verdict == sv.Verdict.PROVED
    assert sv.verify(cast, requires={"t": keyed}).verdict != sv.Verdict.PROVED
    # Ibis's ROW_NUMBER counts from 0.
    report = sv.verify(t.mutate(rn=rn), requires={"t": capped}, ensures=[_.rn <= 999])
    assert [c.proved for c in report.ensures] == [True]
    report = sv.verify(t.mutate(rn=rn), requires={"t": capped}, ensures=[_.rn <= 998])
    assert [c.proved for c in report.ensures] == [False]


def test_the_hint_for_a_rank_out_of_range_names_the_row_cap():
    # #4770: no column bound keeps ROW_NUMBER inside INT; the hint names the
    # row cap that does, and that cap proves it.
    t = ibis.table({"k": "int64", "t": "int64"}, name="t")
    q = "SELECT k, CAST(ROW_NUMBER() OVER (PARTITION BY k ORDER BY t) AS INTEGER) AS rn FROM t"
    lifted = sv.sql(q, tables={"t": t})
    report = sv.verify(lifted)
    [issue] = [i for i in report.errors if i.kind == "cast out of range"]
    assert issue.hint == (
        "it reads a row number or rank, which is at most the number of rows the window"
        " reads: state `sv.max_rows(2**31 - 1)` on the table it reads"
        " (over a join, caps whose product is at most that)"
    )
    capped = sv.verify(lifted, requires={"t": [sv.max_rows(2**31 - 1)]})
    assert capped.verdict == sv.Verdict.PROVED, capped.details()


KB = ibis.table({"g": "int64", "k": "int64", "i": "int64", "b": "boolean"}, name="r")


def _one_back(value, how="range", r=KB):
    make = ibis.range_window if how == "range" else ibis.window
    return r.select("k", x=value.over(make(group_by="g", order_by="k", preceding=1, following=0)))


@pytest.mark.parametrize("value", [KB.i.min(), KB.b.min(), KB.count()], ids=["int", "bool", "n"])
def test_a_range_frame_over_an_integer_needs_a_bound_on_its_key(value):
    """#5721: the engine computes the frame's bound in the key's type, which a key at the
    type's end leaves. The report says so, as for SQL, and a bound on the key rules it out."""
    free = sv.verify(_one_back(value))
    assert free.verdict == sv.Verdict.UNPROVED and "state `(_.k >= " in str(free), str(free)
    bounded = sv.verify(_one_back(value), requires={"r": [_.k.between(0, 1000)]})
    assert bounded.verdict == sv.Verdict.PROVED, str(bounded)
    # A ROWS frame adds nothing to the key.
    assert sv.verify(_one_back(value, "rows")).verdict == sv.Verdict.PROVED


_LAST = ibis.range_window(order_by="k", preceding=1, following=0)
_LAST_M = ibis.range_window(order_by="m", preceding=1, following=0)


@pytest.mark.parametrize(
    ("table", "verdict"),
    [
        (KB.select(x=ibis.ifelse(KB.k > 5, KB.count().over(_LAST), None)), "proved"),
        (KB.select(x=ibis.ifelse(KB.k > 5, KB.i.sum().over(_LAST), None)), "proved_with_checks"),
        (
            KB.group_by("i")
            .aggregate(m=_.k.max())
            .mutate(x=ibis.ifelse(_.i > 5, _.count().over(_LAST_M), None)),
            "proved",
        ),
        (
            KB.mutate(m=KB.k.max().over(ibis.window(group_by="g")))
            .mutate(x=ibis.ifelse(_.m > 5, _.count().over(_LAST_M), None))
            .select("x"),
            "proved",
        ),
        (KB.mutate(x=KB.count().over(_LAST)).filter(_.k.between(0, 1000)).select("x"), "proved"),
    ],
    ids=["case", "sum", "over an aggregate", "keyed on a window", "filtered above"],
)
def test_nothing_above_a_range_frame_hides_its_guard(table, verdict):
    """#6399: the engine computes the bound on every row the window reads."""
    free = sv.verify(table)
    assert free.verdict == "unproved" and "RANGE frame bound" in str(free), str(free)
    bounded = sv.verify(table, requires={"r": [_.k.between(0, 1000)]})
    assert bounded.verdict == verdict, str(bounded)


def test_a_filter_on_a_range_frame_has_its_guard():
    w = ibis.range_window(group_by="g", order_by="k", preceding=1, following=0)
    over = KB.filter(KB.i.min().over(w) > 3).select("k")
    assert sv.verify(over).verdict == sv.Verdict.UNPROVED
    assert sv.verify(over, requires={"r": [_.k.between(0, 1000)]}).verdict == sv.Verdict.PROVED


def test_ibis_and_sql_report_a_range_frame_alike():
    sql = (
        "SELECT k, min(i) OVER (PARTITION BY g ORDER BY k"
        " RANGE BETWEEN 1 PRECEDING AND CURRENT ROW) AS x FROM r"
    )
    found = [
        [(i.kind, i.message, i.hint) for i in sv.verify(e).errors]
        for e in (_one_back(KB.i.min()), sv.sql(sql, tables={"r": KB}))
    ]
    assert found[0] == found[1] != []


def test_a_range_frames_report_does_not_depend_on_the_engine():
    """The engine a refresh names changes no verdict and no listed issue."""
    rows = pa.Table.from_pylist([{"g": 1, "k": 1, "i": 1, "b": True}], KB.schema().to_pyarrow())
    found = []
    for engine in PROFILED:
        node = sv.transform()(lambda r: _one_back(r.i.min(), r=r))
        with pytest.raises(sv.errors.VerificationError) as e:
            node(from_frame(lambda: rows, name="r")).refresh(engine=engine)
        report = e.value.report
        found.append((report.verdict, [(i.kind, i.message, i.hint) for i in report.errors]))
    assert found[0][1] and found == [found[0]] * len(PROFILED)


@pytest.mark.parametrize("kind", ["decimal(10, 2)", "timestamp('UTC')", "timestamp(9)"])
def test_a_range_frames_guard_takes_every_kind_of_value(kind):
    """The checker takes no raise of these types beside a value."""
    r = ibis.table({"k": "int64", "v": kind}, name="r")
    w = ibis.range_window(order_by="k", preceding=1, following=0)
    values = {"min": r.v.min(), "max": r.v.max()}
    if r.v.type().is_decimal():
        values |= {"sum": r.v.sum(), "avg": r.v.mean()}
    for name, value in values.items():
        sql = f"SELECT k, {name}(v) OVER (ORDER BY k RANGE BETWEEN 1 PRECEDING AND CURRENT ROW)"
        lifted = sv.sql(f"{sql} AS x FROM r", tables={"r": r})
        for query in (r.select("k", x=value.over(w)), lifted):
            free = sv.verify(query)
            assert "Overflow in a RANGE frame bound" in str(free), (name, str(free))
            bounded = sv.verify(query, requires={"r": [_.k.between(0, 1000)]})
            assert bounded.verdict != sv.Verdict.UNPROVED, (name, str(bounded))


@pytest.mark.parametrize("above", [False, True], ids=["", "filter above"])
@pytest.mark.parametrize("bound", ["requires", "filter"])
@pytest.mark.parametrize("kind", ["int64", "float64", "timestamp('UTC')", "decimal(10, 2)"])
def test_a_range_frames_guard_leaves_the_rest_of_the_report(kind, bound, above):
    """A bound from the query's own filter counts too, and a `min` of doubles stays
    determined, without which a refresh is refused."""
    r = ibis.table({"k": "int64", "g": "int64", "v": kind}, name="r")
    rows = r.filter(r.k.between(0, 1000)) if bound == "filter" else r
    requires = {"r": [_.k.between(0, 1000)] if bound == "requires" else []}

    def report(how):
        value = rows.v.min().over(how(order_by="k", preceding=1, following=0))
        query = rows.select("k", "g", x=value)
        return sv.verify(query.filter(query.g == 1) if above else query, requires=requires)

    guarded, plain = report(ibis.range_window), report(ibis.window)
    assert guarded.verdict == plain.verdict == sv.Verdict.PROVED, str(guarded)
    assert guarded.deterministic, str(guarded)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_node_with_a_range_frame_of_doubles_is_refreshed(engine, tmp_path):
    """Into a sink, which takes only a result that a rerun gives again."""
    pytest.importorskip("deltalake")
    from sverify.io import DeltaSink

    held = pa.table({"k": [1, 2, 3], "v": [1.5, -0.0, 0.0]})

    @sv.transform(requires={"r": [_.k.between(0, 1000)]})
    def rolling(r):
        w = ibis.range_window(order_by="k", preceding=1, following=0)
        return r.select("k", x=r.v.min().over(w))

    node = rolling(from_frame(lambda: held, name="r")).write(DeltaSink(str(tmp_path / "out")))
    [entry] = node.refresh(engine=engine).nodes
    assert entry.started == "computed"
