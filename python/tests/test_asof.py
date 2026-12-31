"""ASOF joins: the same results as a reference implementation, Lean's
semantics agree with DuckDB's, the ASOF guarantees are proved, and each engine
runs the join as its own as-of join (#3824)."""

import datetime as dt
import json

import duckdb
import ibis
import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from sverify._lean_eval import inline_tables, lean_rows, lean_values
from sverify.engine import connect, substrait_json
from sverify.testing import canonical, duckdb_rows, duckdb_sql

T0 = dt.datetime(2024, 5, 1, 7, 0)


def reference(left, right, tolerance, how):
    """ASOF by definition: per left row, the latest right row of the same
    device at or before it, at most `tolerance` earlier."""
    out = []
    for d, t, a in left:
        matches = [
            r
            for r in right
            if d is not None
            and t is not None
            and r[0] == d
            and r[1] is not None
            and t - tolerance <= r[1] <= t
        ]
        if matches:
            best = max(matches, key=lambda r: r[1])
            out.append((d, t, a, best[1], best[2]))
        elif how == "left":
            out.append((d, t, a, None, None))
    return out


def keyed(value):
    return st.lists(
        st.tuples(
            st.one_of(st.none(), st.integers(0, 2)), st.one_of(st.none(), st.integers(0, 12)), value
        ),
        max_size=10,
        unique_by=lambda r: (r[0], r[1]),
    )


def tables(con, left, right, ts="int64"):
    con.create("acc", ibis.schema({"device": "int64", "ts": ts, "ax": "int64"}), left)
    con.create("gyr", ibis.schema({"device": "int64", "ts": ts, "gx": "int64"}), right)
    return con.table("acc"), con.table("gyr")


@pytest.mark.parametrize("how", ["left", "inner"])
@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(left=keyed(st.integers(0, 9)), right=keyed(st.integers(0, 9)))
def test_asof_join_matches_reference(how, left, right):
    con = connect()
    acc, gyr = tables(con, left, right)
    result = sv.asof_join(acc, gyr, on="ts", by="device", tolerance=3, how=how)
    got = [tuple(r.values()) for r in result.to_pyarrow().to_pylist()]
    assert canonical(got) == canonical(reference(left, right, 3, how))


@pytest.mark.parametrize("how", ["left", "inner"])
@settings(
    max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(left=keyed(st.integers(0, 9)), right=keyed(st.integers(0, 9)))
def test_lean_semantics_of_asof_match_duckdb(how, left, right):
    con = connect()
    acc, gyr = tables(con, left, right)
    sql = ibis.to_sql(
        sv.asof_join(acc, gyr, on="ts", by="device", tolerance=3, how=how), dialect="duckdb"
    )
    expected = [tuple(r.values()) for r in duckdb_sql(con, sql).to_pylist()]
    plan = inline_tables(
        json.loads(substrait_json(con, sql, semantics="duckdb")), {"acc": left, "gyr": right}
    )
    lean = lean_rows(json.dumps(plan))
    assert canonical(lean) == canonical(expected)
    assert duckdb_rows(json.dumps(plan)) == lean


acc_t = ibis.table({"device": "int64", "ts": "timestamp", "ax": "float64"}, name="acc")
gyr_t = ibis.table({"device": "int64", "ts": "timestamp", "gx": "float64"}, name="gyr")
TOL = ibis.interval(milliseconds=10)
KEYS = {
    # `ts - tolerance` overflows only at the smallest timestamp: the bound
    # that rules it out is inferred (#244).
    "acc": [sv.unique("device", "ts"), _.device.notnull(), _.ts.notnull()],
    "gyr": [sv.unique("device", "ts")],
}
GUARANTEES = [
    _.ts_right.isnull() | (_.ts_right <= _.ts),
    _.ts_right.isnull() | (_.ts_right >= _.ts - TOL),
]


@pytest.mark.parametrize("how", ["left", "inner"])
def test_asof_guarantees_are_proved(how):
    report = sv.verify(
        sv.asof_join(acc_t, gyr_t, on="ts", by="device", tolerance=TOL, how=how),
        requires=KEYS,
        ensures=GUARANTEES,
        on_inferred="ignore",  # ts - tolerance's bound
    )
    assert report.verdict == sv.Verdict.PROVED, str(report)


@pytest.mark.slow
def test_ties_on_the_right_keep_the_guarantees():
    """Two gyroscope readings at the same instant: which one is "the latest"
    is up to the engine. The guarantees hold for either pick (D24), and the
    report names the ranking window as the place a rerun may differ."""
    report = sv.verify(
        sv.asof_join(acc_t, gyr_t, on="ts", by="device", tolerance=TOL),
        requires={"acc": KEYS["acc"]},
        ensures=GUARANTEES,
        on_inferred="ignore",
    )
    assert report.verdict == sv.Verdict.PROVED, str(report)
    assert not report.deterministic
    assert [p.op for p in report._tie_places] == ["window"]


@pytest.mark.parametrize("tolerance", [None, TOL], ids=["no tolerance", "tolerance"])
@pytest.mark.parametrize("how", ["left", "inner"])
def test_a_key_on_the_right_side_alone_determines_the_match(how, tolerance):
    """With `(device, ts)` unique on the right side alone, each left row
    matches one right row however the left rows are numbered, ties among
    them included: the report is deterministic and lists no place a rerun
    may differ (#4675, ruling 488)."""
    report = sv.verify(
        sv.asof_join(acc_t, gyr_t, on="ts", by="device", tolerance=tolerance, how=how),
        requires={"gyr": KEYS["gyr"]},
        on_inferred="ignore",
    )
    assert report.deterministic, str(report)
    assert not report._tie_places and not report._class_places


def test_aligning_100hz_with_130hz():
    """An accelerometer at 100 Hz and a gyroscope at 130 Hz: each
    accelerometer sample gets the latest gyroscope sample, at most 10 ms old."""
    con = connect()
    acc = [(1, T0 + dt.timedelta(microseconds=10_000 * i), float(i)) for i in range(100)]
    gyr = [(1, T0 + dt.timedelta(microseconds=round(1e6 * i / 130)), float(i)) for i in range(130)]
    con.create("acc", acc_t.schema(), acc)
    con.create("gyr", gyr_t.schema(), gyr)

    @sv.transform(requires=KEYS, ensures=GUARANTEES, on_inferred="ignore")
    def aligned(acc, gyr):
        return sv.asof_join(acc, gyr, on="ts", by="device", tolerance=TOL)

    rows = aligned(con.table("acc"), con.table("gyr")).to_pyarrow().to_pylist()
    report = aligned.report
    assert report is not None and report.verdict == sv.Verdict.PROVED
    assert len(rows) == 100
    # The gyroscope samples every 7.7 ms, so every sample finds a partner.
    assert all(r["ts_right"] is not None for r in rows)
    assert max(r["ts"] - r["ts_right"] for r in rows) <= dt.timedelta(milliseconds=10)


def _bound(rows_left: int, rows_right: int, groups: int):
    """A connection holding two Arrow tables, and the two tables."""
    import pyarrow as pa

    con = connect()
    for name, n in (("l", rows_left), ("r", rows_right)):
        con.put(name, pa.table({"device": [i % groups for i in range(n)], "ts": list(range(n))}))
    return con, con.table("l"), con.table("r")


def test_a_tolerance_under_a_quantile_is_not_written_natively():
    """`Rel.tolerateSites_refines` covers a plan whose measures an order of the rows
    decides (`Rel.closedB`): above a quantile the site says so (`closed`), and
    Polars's writer refuses its own as-of join with the tolerance (#4265)."""
    from sverify.errors import RouteError

    con, left, right = _bound(50, 50, 2)
    joined = sv.asof_join(left, right, on="ts", by="device", tolerance=5)
    report = sv.verify(
        joined.aggregate(q=joined.ts_right.quantile(0.5)), requires={"l": [_.ts >= 0]}
    )
    (site,) = report._asof_checks
    assert site["ranked"] and site["tolerance_kinded"] and not site["closed"]
    with pytest.raises(RouteError, match=r"quantile is not \(#4265\)"):
        report.run(con, "polars")
    plain = sv.verify(joined, requires={"l": [_.ts >= 0]})
    assert [c["closed"] for c in plain._asof_checks] == [True]


@pytest.mark.parametrize(
    ("engine", "tolerance"), [("duckdb", None), ("polars", None), ("duckdb", 5)]
)
def test_a_join_of_many_rows_in_one_group_runs_as_the_engines_own(tmp_path, engine, tolerance):
    """20,000 rows a side in one `by` group are 4·10⁸ pairs for a range join
    that compares them all, which no engine runs (#3824): each runs its
    sorted as-of join, over Arrow tables and over files. With a tolerance
    DuckDB runs the plan's range join, which skips most pairs. Before, a run
    counted the pairs and refused more than `max_pairs`."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from sverify._scan import Scan

    n = 20_000
    schema = pa.schema([("device", pa.int64()), ("ts", pa.int64())])
    table = pa.table({"device": [0] * n, "ts": list(range(n))}, schema=schema)
    held, files = connect(), connect()
    for name in ("l", "r"):
        held.put(name, table)
        pq.write_table(table, tmp_path / f"{name}.parquet")
        files.put(name, Scan((str(tmp_path / f"{name}.parquet"),), schema))
    for con in (held, files):
        report = sv.verify(
            sv.asof_join(con.table("l"), con.table("r"), on="ts", by="device", tolerance=tolerance),
            on_inferred="ignore",
        )
        out = report.run(con, engine)
        assert out.column("ts").to_pylist() == out.column("ts_right").to_pylist()
        assert out.num_rows == n


def test_left_rows_that_share_a_key_each_keep_their_match():
    """#1517: left rows with the same `(by, on)`, a NULL `on` among them, each
    get an output row. The ranking is per left row, so none is dropped."""
    import pyarrow as pa

    con = sv.connect()
    left = {"sym": ["a", "a", "a", "b"], "t": [10, 10, None, 5], "qty": [1, 2, 3, 4]}
    con.put("l", pa.table(left))
    con.put("r", pa.table({"sym": ["a", "a", "b"], "t": [8, 9, 1], "px": [100, 101, 50]}))
    j = sv.asof_join(con.table("l"), con.table("r"), on="t", by="sym")
    report = sv.verify(j, on_inferred="ignore")
    for engine in ("duckdb", "polars"):
        out = report.run(con, engine)
        assert sorted(out.column("qty").to_pylist()) == [1, 2, 3, 4], engine
        qty, px = out.column("qty").to_pylist(), out.column("px").to_pylist()
        rows = dict(zip(qty, px, strict=True))
        assert rows == {1: 101, 2: 101, 3: None, 4: 50}, engine


@pytest.mark.parametrize("how", ["left", "inner"])
def test_a_left_key_is_a_key_of_the_join(how):
    """At most one output row per left row (#1992): the ranking keeps one row
    per numbered left row, and a key of the left table determines that number,
    so the left key is a key of the output. Without it nothing is claimed."""
    j = sv.asof_join(acc_t, gyr_t, on="ts", by="device", tolerance=TOL, how=how)
    ensures = [sv.unique("device", "ts")]
    requires = {"acc": [_.device.notnull()]}
    assert (
        sv.verify(j, requires=requires, ensures=ensures, on_inferred="ignore").verdict
        == sv.Verdict.UNPROVED
    )
    assert (
        sv.verify(j, requires=KEYS, ensures=ensures, on_inferred="ignore").verdict
        == sv.Verdict.PROVED
    )


@pytest.mark.parametrize(("how", "tolerance"), [("left", None), ("left", TOL), ("inner", None)])
def test_a_left_join_has_the_shape_that_keeps_every_left_row(how, tolerance):
    """`asof_join(how="left")`'s plan has the shape `AsofSite.left_exactly_one`
    is about: every result has one row per left row (#1992). An inner join
    drops the left rows without a match, so it has not."""
    j = sv.asof_join(acc_t, gyr_t, on="ts", by="device", tolerance=tolerance, how=how)
    report = sv.verify(j, on_inferred="ignore")
    assert [c["left_exact"] for c in report._asof_checks] == [how == "left"]


@pytest.mark.parametrize("how", ["left", "inner"])
def test_a_left_key_off_the_join_columns_survives(how):
    """The issue's shape: facts keyed on `order_id`, a dimension keyed on
    `(customer_id, ts)`; `unique(order_id)` holds after the as-of join."""
    orders = ibis.table(
        {"order_id": "int64", "customer_id": "int64", "ts": "int64", "qty": "int64"}, name="orders"
    )
    tiers = ibis.table({"customer_id": "int64", "ts": "int64", "tier": "string"}, name="tiers")
    j = sv.asof_join(orders, tiers, on="ts", by="customer_id", how=how)
    report = sv.verify(
        j,
        requires={
            "orders": [sv.unique("order_id")],
            "tiers": [sv.unique("customer_id", "ts")],
        },
        ensures=[sv.unique("order_id")],
        on_inferred="ignore",
    )
    assert report.verdict == sv.Verdict.PROVED, str(report)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT l.device, l.ts, r.ts AS rts FROM l ASOF LEFT JOIN r"
        " ON l.device = r.device AND l.ts >= r.ts",
        "SELECT l.ts, r.ts AS rts FROM l ASOF JOIN r ON l.ts >= r.ts",
    ],
)
def test_the_lifts_asof_join_is_an_as_of_site_too(sql):
    """The checker reads DuckDB's `ASOF JOIN`, as the lift writes it, as an
    as-of join (`Rel.asofSite`, ruling 162 A2), and DuckDB runs it as one."""
    con, _, _ = _bound(30, 40, 3)
    schema = ibis.schema({"device": "int64", "ts": "int64"})
    report = sv.verify(sql, tables={"l": schema, "r": schema})
    (site,) = report._asof_checks
    assert site["form"] == "lift" and not site["tolerance"]
    assert len(site["keys"]) == (1 if "device =" in sql else 0)
    assert report.run(con, "duckdb").num_rows == 30


NATIVE_KINDS = {
    "int": ("int64", lambda i: i),
    "double": ("float64", lambda i: (float("nan"), -0.0, 0.0, 1.5, 2.5, 1e6, float("inf"))[i]),
    "date": ("date", lambda i: dt.date(2024, 1, 1) + dt.timedelta(days=i)),
    "timestamp": ("timestamp", lambda i: dt.datetime(2024, 1, 1) + dt.timedelta(hours=i)),
    "string": ("string", lambda i: f"t{i:02d}"),
}
"""The kinds of `on` column every engine's as-of join is probed on, each as a
type and seven values. The doubles hold NaN, both zeros and `+inf`: NaN is the
greatest value and the zeros are one (D31)."""

#: A tolerance on an integer `on` column, by name: none, the usual one, zero,
#: a negative one and a NULL (neither matches any row), and a column of the
#: left table.
TOLERANCES = {
    "none": lambda left: None,
    "two": lambda left: 2,
    "zero": lambda left: 0,
    "negative": lambda left: -1,
    "null": lambda left: ibis.null("int64"),
    "column": lambda left: left.id % 3,
}


def _asof_tables(con, kind, left, right):
    """`l(k, t, id)` and `r(k, t, v)` with `t` of the kind; rows are `(k, t, id)`
    and `(k, t, v)` with `t` an int or None."""
    ty, f = NATIVE_KINDS[kind]
    conv = lambda rows: [(k, None if t is None else f(t), x) for k, t, x in rows]  # noqa: E731
    con.create("l", ibis.schema({"k": "int64", "t": ty, "id": "int64"}), conv(left))
    con.create("r", ibis.schema({"k": "int64", "t": ty, "v": "int64"}), conv(right))
    return con.table("l"), con.table("r"), f


def _enc(v):
    """A value as Lean reads it: a date is its day, a timestamp its microseconds."""
    if isinstance(v, dt.datetime):
        return (v - dt.datetime(1970, 1, 1)) // dt.timedelta(microseconds=1)
    if isinstance(v, dt.date):
        return (v - dt.date(1970, 1, 1)).days
    return v


def _lean_allowed(expr, kind, left, right):
    """The rows `Rel.eval` allows for each left row: its output over each choice
    among the tied latest right rows (variant `j` keeps the `j`-th row of every
    group of right rows that share `(k, t)`), by left id."""
    from sverify.ibis_substrait import to_substrait_json

    f = NATIVE_KINDS[kind][1]
    plan = to_substrait_json(expr)
    groups: dict = {}
    for r in right:
        # Right rows tie where their times are equal: the two zeros are.
        groups.setdefault((r[0], None if r[1] is None else f(r[1])), []).append(r)
    allowed: dict[int, set] = {}
    for j in range(max([len(g) for g in groups.values()], default=1)):
        kept = [g[j % len(g)] for g in groups.values()]
        enc = lambda rows: [(k, _enc(None if t is None else f(t)), x) for k, t, x in rows]  # noqa: E731
        # A plan of its own per variant: `inline_tables` writes into the plan.
        rows = inline_tables(json.loads(plan), {"l": enc(left), "r": enc(kept)})
        # `lean_rows` reads no doubles; `lean_values` reads them as printed.
        read = lean_values if kind == "double" else lean_rows
        for out in read(json.dumps(rows)):
            allowed.setdefault(out[2], set()).add(out)
    return allowed


ROWS = st.lists(
    st.tuples(st.one_of(st.none(), st.integers(0, 2)), st.one_of(st.none(), st.integers(0, 6))),
    max_size=8,
)


#: Both sides with their times descending within a key, NULL times on both and
#: repeated times: Polars's `join_asof` with `by` gives other rows for these
#: unless its sides are sorted first (polars-join-asof).
UNSORTED = (
    [(1, 6), (1, 5), (2, 4), (1, 5), (1, None), (2, 1), (None, 3)],
    [(1, 5), (2, 3), (1, 5), (1, 2), (1, None), (2, 0), (None, 3), (1, 0)],
)


def _check_allowed(engine, kind, how, left, right, tolerance=None, requires=None):
    """Run the as-of join of the rows on `engine` and check each output row
    against `Rel.eval`'s: each left row, equal ones included, keeps one latest
    right row whole, or none; NULL keys and NULL times never match. The rows
    are equal where `(by, on)` is unique on the right, and one of the rows its
    choices among tied right rows give (rulings 162 A5, A6 and 424)."""
    left = [(k, t, i) for i, (k, t) in enumerate(left)]
    right = [(k, t, 100 + i) for i, (k, t) in enumerate(right)]
    con = connect()
    lt, rt, _ = _asof_tables(con, kind, left, right)
    tol = tolerance(lt) if tolerance is not None else None
    expr = sv.asof_join(lt, rt, on="t", by="k", how=how, tolerance=tol)
    report = (
        sv.verify(expr, on_inferred="ignore")
        if requires is None
        else sv.verify(expr, requires=requires)
    )
    (site,) = report._asof_checks
    assert (site["form"], site["tolerance"]) == ("builder", tol is not None)
    out = [tuple(_enc(v) for v in r.values()) for r in report.run(con, engine).to_pylist()]
    allowed = _lean_allowed(expr, kind, left, right)
    assert sorted(r[2] for r in out) == sorted(allowed)
    for row in out:
        assert _same(row) in {_same(r) for r in allowed[row[2]]}, row


def _same(row):
    """A row with every NaN the one NaN, so that rows compare."""
    return tuple("nan" if isinstance(v, float) and v != v else v for v in row)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("kind", NATIVE_KINDS)
@pytest.mark.parametrize("how", ["left", "inner"])
@settings(
    max_examples=15, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(left=ROWS, right=ROWS)
@example(left=UNSORTED[0], right=UNSORTED[1])
def test_an_engines_as_of_join_gives_a_row_the_plan_allows(engine, kind, how, left, right):
    """DuckDB's `ASOF JOIN` and Polars's `join_asof` (#1447 item 6, #3824), on
    every kind of `on` column they are probed on. The rows come in any order:
    with `by`, Polars checks no sortedness, so its rows rest on the
    translation's sort (ruling 424 G8)."""
    _check_allowed(engine, kind, how, left, right)


@pytest.mark.parametrize("tolerance", [t for t in TOLERANCES if t != "none"])
@pytest.mark.parametrize("how", ["left", "inner"])
@settings(
    max_examples=15, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(left=ROWS, right=ROWS)
@example(left=UNSORTED[0], right=UNSORTED[1])
def test_a_tolerance_runs_as_the_plans_range_join_on_duckdb(tolerance, how, left, right):
    """No engine's as-of join takes a tolerance. DuckDB runs the plan as it is
    stated, a range join that skips most pairs, so the rows are `Rel.eval`'s
    (ruling 424, amendment E). A NULL or a negative tolerance matches nothing."""
    _check_allowed("duckdb", "int", how, left, right, TOLERANCES[tolerance])


#: The left times are in a range that `on - tolerance` cannot leave: with it
#: stated, the checker finds no runtime error in the plan.
BOUNDED = {"l": [_.t >= 0, _.t <= 100]}


@pytest.mark.parametrize("tolerance", ["two", "zero", "negative"])
@pytest.mark.parametrize("how", ["left", "inner"])
def test_polars_checks_a_tolerance_on_the_pair_its_join_matched(tolerance, how):
    """For a plan the checker finds free of runtime errors, Polars runs a
    tolerance as its `join_asof`, then the tolerance's condition on each
    matched pair: the latest earlier row is within the tolerance or none is,
    so the rows are `Rel.eval`'s (ruling 424, amendment E). The sides are
    unsorted, with ties, NULL keys and NULL right times."""
    left = [(k, t) for k, t in UNSORTED[0] if t is not None]
    _check_allowed("polars", "int", how, left, UNSORTED[1], TOLERANCES[tolerance], BOUNDED)


@pytest.mark.parametrize("how", ["left", "inner"])
def test_polars_refuses_a_null_tolerance(how):
    """A NULL tolerance's bound `on - NULL` has no numeric kind in the model, so
    `Rel.tolerateSites_refines` doesn't cover it (`AsofSite.toleranceKinded`),
    and Polars refuses rather than run an unproved form. It matches nothing, and
    DuckDB runs it as the plan's range join."""
    from sverify.errors import RouteError

    left = [(k, t) for k, t in UNSORTED[0] if t is not None]
    with pytest.raises(RouteError, match=r"tolerance is run natively only"):
        _check_allowed("polars", "int", how, left, UNSORTED[1], TOLERANCES["null"], BOUNDED)


def test_a_tolerance_needs_its_bound_declared_and_then_runs_as_join_asof():
    """With no range stated, `verify` infers the bound that keeps
    `on - tolerance` from overflowing, and the run is refused before any
    engine is asked, as on every engine, naming the `requires` line. With that
    line declared, the plan carries no check, and Polars runs its `join_asof`
    with the tolerance on the matched pair."""
    from sverify.engine import written_plan
    from sverify.report import UnverifiedRunError
    from sverify_polars.engine import to_lazy

    con, left, right = _bound(50, 50, 2)
    joined = sv.asof_join(left, right, on="ts", by="device", tolerance=5)
    with pytest.raises(UnverifiedRunError, match=r"needs .*ts.* declare it in requires"):
        sv.verify(joined).run(con, "polars")
    report = sv.verify(joined, requires={"l": [_.ts >= 0]})
    out = report.run(con, "polars")
    assert out.num_rows == 50
    assert out.column("ts").to_pylist() == out.column("ts_right").to_pylist()
    # The run took the form, not a range join: the plan carries no check
    # (`guard_free`), and its translation without checks is `join_asof`.
    assert report._guard_free and report.internal_plan is not None
    tables = {n: con.get(n) for n in ("l", "r")}
    lf = to_lazy(written_plan(report.internal_plan), tables, guards=False)
    assert "ASOF JOIN" in lf.explain()


def test_a_tolerance_with_its_check_left_is_refused_on_polars_with_its_exits_named():
    """Where the run keeps the check of `on - tolerance` (an unverified run of
    a plan with no range stated, so not proved), Polars refuses a tolerance:
    it checks the tolerance on the matched pair, and its range join would
    compare every pair. The refusal names the precondition and DuckDB
    (#3833). `on_inferred="ignore"` is no such run: it checks the inferred
    bound on the data, and the join runs."""
    import warnings

    from sverify.errors import UnsupportedError

    con, left, right = _bound(10, 10, 2)
    joined = sv.asof_join(left, right, on="ts", by="device", tolerance=5)
    assert sv.verify(joined, on_inferred="ignore").run(con, "polars").num_rows == 10
    report = sv.verify(joined)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(UnsupportedError, match=r"tolerance.*requires.*engine='duckdb'.*#3833"):
            report.run(con, "polars", unverified=True)
        assert report.run(con, "duckdb", unverified=True).num_rows == 10


@pytest.mark.parametrize("how", ["left", "inner"])
def test_a_tolerance_that_overflows_raises_on_duckdb(how):
    """`on - tolerance` overflows at the smallest integer: DuckDB's range join
    checks the condition on the pair, and raises (D16)."""
    import pyarrow as pa

    low = -(2**63)
    schema = pa.schema([("k", pa.int64()), ("t", pa.int64())])
    con = connect()
    con.put("l", pa.table({"k": [1], "t": [low + 1]}, schema=schema))
    con.put("r", pa.table({"k": [1], "t": [low]}, schema=schema))
    j = sv.asof_join(con.table("l"), con.table("r"), on="t", by="k", tolerance=5, how=how)
    with pytest.raises(Exception, match="(?i)overflow|out of range|fit"):
        sv.verify(j, on_inferred="ignore").run(con, "duckdb", check_requires=False)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_join_on_a_column_kind_no_engine_is_probed_on_is_refused(engine):
    """A time of day is a kind no engine's as-of join is probed on. The plan
    proves, and its run is refused with the exits named: sverify runs no as-of
    join it built as a pairwise join (ruling 424 Q2)."""
    import pyarrow as pa

    from sverify.errors import RouteError

    con = connect()
    for name, t in (("l", dt.time(7, 0)), ("r", dt.time(6, 0))):
        con.put(name, pa.table({"k": [1], "t": pa.array([t], pa.time64("us"))}))
    report = sv.verify(sv.asof_join(con.table("l"), con.table("r"), on="t", by="k"))
    with pytest.raises(RouteError, match=r"asof_join is not .*cast the column.*another engine"):
        report.run(con, engine)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("how", ["left", "inner"])
def test_the_rows_come_in_the_references_order(engine, how):
    """Where a run gives its rows as a sequence, they come in `Rel.eval`'s
    order, whichever join the engine runs: the reference's ranking sorts the
    matches by the right time, latest first, and its numbering the left rows
    by `by` and `on` (`windowEval` sorts by its keys, stably)."""
    from sverify.engine import plan_json, run_plan, written_plan

    left = [(2, 7, 0), (1, 9, 1), (1, 5, 2), (None, 3, 3), (2, None, 4), (1, 2, 5), (2, 9, 6)]
    right = [(1, 4, 100), (2, 6, 101), (1, 8, 102), (2, 1, 103)]
    con = connect()
    lt, rt, _ = _asof_tables(con, "int", left, right)
    plan = written_plan(plan_json(con, sv.asof_join(lt, rt, on="t", by="k", how=how)))
    expected = lean_rows(json.dumps(inline_tables(json.loads(plan), {"l": left, "r": right})))
    got = [tuple(r.values()) for r in run_plan(con, plan, engine).to_pylist()]
    assert got == expected


def test_the_sql_of_an_as_of_join_is_the_engines_own():
    """DuckDB's SQL of an as-of join is `ASOF [LEFT] JOIN`, whatever the kind
    of its `on` column; with a tolerance it is the plan's range join. No path
    to the writer needs the report's sites."""
    from sverify.engine import written_plan
    from sverify.sql import to_sql

    def sql(j):
        report = sv.verify(j, on_inferred="ignore")
        assert report.internal_plan is not None
        return to_sql(json.loads(written_plan(report.internal_plan)), "duckdb")

    con = connect()
    lt, rt, _ = _asof_tables(con, "int", [(1, 5, 1)], [(1, 4, 100)])
    assert "ASOF LEFT JOIN" in sql(sv.asof_join(lt, rt, on="t", by="k"))
    plain = sql(sv.asof_join(lt, rt, on="t", by="k", how="inner"))
    assert "ASOF JOIN" in plain and "ASOF LEFT JOIN" not in plain
    assert "ASOF" not in sql(sv.asof_join(lt, rt, on="t", by="k", tolerance=2))
    con.create("fl", ibis.schema({"k": "int64", "t": "float64"}), [(1, 5.0)])
    con.create("fr", ibis.schema({"k": "int64", "t": "float64"}), [(1, 4.0)])
    assert "ASOF" in sql(sv.asof_join(con.table("fl"), con.table("fr"), on="t", by="k"))
    # What the plan does above the join stays above the engine's join.
    above = sv.asof_join(lt, rt, on="t", by="k")
    assert "ASOF LEFT JOIN" in sql(above.filter(above.v > 100))


def test_polars_runs_the_join_as_join_asof():
    """The Polars translation runs the join as `join_asof`; with `by` columns
    Polars 2.2.0 runs it on the in-memory engine, a fallback the report names
    (polars-join-asof)."""
    from sverify.engine import written_plan
    from sverify_polars.engine import disallowed_fallbacks, fallback_nodes, to_lazy

    con = connect()
    lt, rt, _ = _asof_tables(con, "int", [(1, 5, 1)], [(1, 4, 100)])
    tables = {n: con.get(n) for n in ("l", "r")}
    for by in ("k", ()):
        report = sv.verify(sv.asof_join(lt, rt, on="t", by=by))
        assert report.internal_plan is not None
        lf = to_lazy(written_plan(report.internal_plan), tables)
        assert "ASOF JOIN" in lf.explain()
        assert any("__sv_asof_l" in n for n in fallback_nodes(lf)) == bool(by)
        assert not disallowed_fallbacks(lf)


@pytest.mark.parametrize("how", ["left", "inner"])
def test_the_lift_of_the_native_sql_is_the_same_site(how):
    """Round trip (A6): the lift reads the ASOF JOIN the writer emits as an
    as-of site of the same keys, `on` columns and join type."""
    from sverify.engine import written_plan
    from sverify.sql import to_sql

    con = connect()
    lt, rt, _ = _asof_tables(con, "int", [(1, 5, 1)], [(1, 4, 100)])
    report = sv.verify(sv.asof_join(lt, rt, on="t", by="k", how=how))
    assert report.internal_plan is not None
    sql = to_sql(json.loads(written_plan(report.internal_plan)), "duckdb", rows="multiset")
    assert "ASOF" in sql
    schema = {"k": "int64", "t": "int64"}
    lifted = sv.verify(
        sql,
        tables={
            "l": ibis.schema({**schema, "id": "int64"}),
            "r": ibis.schema({**schema, "v": "int64"}),
        },
    )
    (a,), (b,) = report._asof_checks, lifted._asof_checks
    assert (b["form"], a["form"]) == ("lift", "builder")
    assert {x: a[x] for x in ("keys", "lon", "ron", "outer")} == {
        x: b[x] for x in ("keys", "lon", "ron", "outer")
    }


def _ranked_asof(left, right, keep):
    """`asof_join`'s plan with its last filter replaced: `keep(rank)` over the
    rank (0 for the latest right row), so `rank <= 1` keeps two matches."""
    from sverify.asof import RANK, ROW

    left = left.mutate(**{ROW: ibis.row_number().over(order_by=[left["k"], left["t"]])})
    joined = left.join(right, [left["k"] == right["k"], right["t"] <= left["t"]], how="left")
    latest = ibis.window(group_by=[joined[ROW]], order_by=ibis.desc(joined["t_right"]))
    ranked = joined.mutate(**{RANK: ibis.row_number().over(latest)})
    return ranked.filter(keep(ranked[RANK])).drop(ROW, RANK, "k_right")


def _agree_with_the_range_join(expr, con, left, right):
    """DuckDB's and Polars's rows of a plan over the rows `left` and `right`,
    which are `Rel.eval`'s of the plan as written, its range join."""
    from sverify.ibis_substrait import to_substrait_json

    report = sv.verify(expr, on_inferred="ignore")
    plan = inline_tables(json.loads(to_substrait_json(expr)), {"l": left, "r": right})
    lean = canonical(lean_rows(json.dumps(plan)))
    native = report.run(con, "duckdb").to_pylist()
    for engine in ("duckdb", "polars"):
        rows = report.run(con, engine).to_pylist()
        assert canonical([tuple(r.values()) for r in rows]) == lean, engine
    return native


@pytest.mark.parametrize(
    "above",
    [
        lambda j: j.filter(j.v > 100),
        lambda j: j.filter(j.v.isnull()),
        lambda j: j.mutate(w=j.v + 1).filter(j.id > 1),
    ],
    ids=["filter v", "filter null", "mutate and filter"],
)
def test_a_filter_above_an_asof_join_is_not_dropped(above):
    """A filter on the join's output stays: the site is the join, and what the
    plan does above it is not the engine's join's to drop."""
    con = connect()
    left = [(1, 5, 1), (1, 9, 2), (2, 7, 3)]
    right = [(1, 4, 100), (1, 8, 101), (2, 6, 102)]
    lt, rt, _ = _asof_tables(con, "int", left, right)
    _agree_with_the_range_join(above(sv.asof_join(lt, rt, on="t", by="k")), con, left, right)


def test_a_ranking_that_keeps_more_than_the_latest_row_is_the_users_own_join():
    """`rank <= 1` keeps the two latest right rows per left row: no as-of join
    returns that. The plan is not a builder's, so it runs as the range join
    it is (ruling 424 Q2)."""
    con = connect()
    left, right = [(1, 9, 1), (1, 5, 2)], [(1, 4, 100), (1, 8, 101), (1, 7, 102)]
    lt, rt, _ = _asof_tables(con, "int", left, right)
    out = _agree_with_the_range_join(_ranked_asof(lt, rt, lambda r: r <= 1), con, left, right)
    assert len(out) == 3


def test_a_report_read_back_keeps_its_as_of_joins():
    """#1863: a report read back from JSON keeps the plan's as-of joins, and
    runs as the report it was written from. `asof_max_pairs` stays a key of
    the format and holds nothing (#3824)."""
    con, left, right = _bound(1000, 1000, 1)
    report = sv.verify(sv.asof_join(left, right, on="ts", by="device"))
    assert report._asof_checks
    text = report.to_json()
    assert json.loads(text)["run_checks"]["asof_max_pairs"] is None
    back = sv.Report.from_json(text)
    assert back._asof_checks == report._asof_checks
    again = sv.Report.from_substrait(report.to_substrait())
    assert again.run(con, "polars").num_rows == 1000


def test_the_join_keeps_a_column_named_as_its_own_helpers():
    """#4271: a left column named `_asof_row` or `_asof_rank` stays in the
    output; the join's own columns take names neither side has."""
    left = ibis.table({"ts": "int64", "_asof_row": "string", "_asof_rank": "int64"}, name="l")
    right = ibis.table({"ts": "int64", "_asof_row_": "string"}, name="r")
    out = sv.asof_join(left, right, on="ts")
    assert out.columns == ("ts", "_asof_row", "_asof_rank", "ts_right", "_asof_row_")


def test_the_row_number_has_no_name_of_the_users_in_any_case():
    """#6778: DuckDB and Spark read `_ASOF_ROW` and `_asof_row` as one name."""
    left = ibis.table({"ts": "int64", "_ASOF_ROW": "int64"}, name="l")
    right = ibis.table({"ts": "int64", "_Asof_Rank": "int64"}, name="r")
    con = duckdb.connect()
    con.execute('CREATE TABLE l AS SELECT * FROM (VALUES (1, 7), (5, NULL)) t(ts, "_ASOF_ROW")')
    con.execute('CREATE TABLE r AS SELECT * FROM (VALUES (0, 3), (4, 4)) t(ts, "_Asof_Rank")')
    out = sv.asof_join(left, right, on="ts")
    assert out.columns == ("ts", "_ASOF_ROW", "ts_right", "_Asof_Rank")
    rows = con.execute(str(ibis.to_sql(out, dialect="duckdb"))).fetchall()
    assert sorted(rows) == [(1, 7, 0, 3), (5, None, 4, 4)]
