"""The margin check of a threshold on a double `SUM` (#929, `Rel.marginCheck`).

A filter `SUM(x) > t` over an aggregate keeps a group on an engine as on the
reference when the engine's sum is farther from `t` than twice its bound, a
bound per group from its count and `Σ|x|` (`StdModel.margin_check` in
`float-bounds/FloatBounds/Margin.lean`). The checker writes the check as a
plan of its own; `Report.run` runs it on the engine first and raises if it
flags a group, or, with `on_inferred="warn"`, warns and counts them.
"""

import copy
import json
import warnings

import duckdb
import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import _plugins
from sverify.engine import run_plan, written_plan
from sverify.engines import PLUGIN_API, EnginePlugin
from sverify.errors import InferredWarning, PreconditionError

ORDERS = ibis.table({"customer_id": "int64", "amount": "float64"}, name="orders")
HAVING = ORDERS.group_by("customer_id").aggregate(total=_.amount.sum()).filter(_.total > 1000)
REQUIRES = {"orders": [_.amount >= 0]}


@pytest.fixture(scope="module")
def having() -> sv.Report:
    return sv.verify(HAVING, requires=REQUIRES)


@pytest.fixture(scope="module")
def having_warn() -> sv.Report:
    """Any finite amounts, the flagged groups kept."""
    return sv.verify(
        HAVING, requires={"orders": [_.amount.between(-1e300, 1e300)]}, on_inferred="warn"
    )


def _con(ids: list[int], amounts: list[float]) -> sv.engine.Connection:
    c = sv.connect()
    c.put("orders", pa.table({"customer_id": ids, "amount": amounts}))
    return c


def _flagged(groups: list[list[float]], t: float) -> int:
    """The check in Python's doubles, on sums every order agrees on."""
    tiny = 2.0**-1022
    out = 0
    for xs in groups:
        n = len(xs)
        v, a = sum(xs), sum(abs(x) for x in xs)
        c = (8.0 * n + 16.0) * 2.0**-53
        if not abs(v - t) > c * (a + n * tiny) or n > 2**32:
            out += 1
    return out


def test_the_checker_writes_the_check_and_the_rows_are_exact_given_it(having):
    r = having
    assert r.verdict == sv.Verdict.PROVED_WITH_CHECKS
    assert len(r._margin_checks) == 1
    assert r._margin_checks[0]["column"] == "total"
    assert r._rows_exact is not None and all(r._rows_exact.values())
    # No row cap: the SUM's bound is per group, from its own values.
    assert (r._epsilon or {})["total"]["theorem"] == "FloatBounds.StdModel.epsilon_group"
    # Without the check the threshold rule refuses the plan, as before (#568).
    off = sv.verify(HAVING, requires=REQUIRES, on_inferred="off")
    assert off._margin_checks == []
    assert off._rows_exact is not None and not any(off._rows_exact.values())


def test_a_filter_no_static_bound_needs_has_no_check():
    """A threshold outside the sums' range, widened by their bound, is
    decided statically (`rule_threshold`)."""
    capped = {"orders": [_.amount.between(0, 1), sv.max_rows(10)]}
    r = sv.verify(HAVING, requires=capped)
    assert r._margin_checks == []


@pytest.mark.parametrize("engine", ["duckdb", pytest.param("polars", marks=pytest.mark.slow)])
def test_far_groups_pass_and_a_near_one_is_refused(having, engine):
    r = having
    far = _con([1, 1, 2, 3], [600.0, 500.0, 5000.0, 10.0])
    got = sorted(r.run(far, engine).to_pylist(), key=lambda row: row["customer_id"])
    assert got == [{"customer_id": 1, "total": 1100.0}, {"customer_id": 2, "total": 5000.0}]
    # 500 + 500 is the threshold itself: the engine's sum may fall either side.
    near = _con([1, 1, 2], [500.0, 500.0, 5000.0])
    with pytest.raises(PreconditionError, match=r"1 group\(s\) have total within its bound"):
        r.run(near, engine)


def test_a_check_that_names_one_engine_runs_there_alone(having, install_plugins):
    """A check that a loaded engine alone needs names it alone (ruling 547): a run on DuckDB skips
    it, and one on that engine makes it. DuckDB computes for the engine here."""
    install_plugins(("mydb", EnginePlugin(engine="mydb", built_for=PLUGIN_API)))
    [check] = having._margin_checks
    r = copy.copy(having)
    r._margin_checks = [check | {"engines": {"mydb": check["engines"]["duckdb"]}}]
    near = _con([1, 1, 2], [500.0, 500.0, 5000.0])
    r.run(near, "duckdb")
    assert r._check_margins(near, "duckdb", "duckdb") == 0
    with pytest.raises(PreconditionError, match=r"1 group\(s\) have total within its bound"):
        r._check_margins(near, "duckdb", "mydb")


def test_warn_keeps_the_flagged_groups_and_counts_them(having_warn):
    r = having_warn
    near = _con([1, 1, 2], [500.0, 500.0, 5000.0])
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        got = r.run(near, "duckdb").to_pylist()
    assert got == [{"customer_id": 2, "total": 5000.0}]
    assert r._margin_flags == {"duckdb": 1}
    assert any(isinstance(x.message, InferredWarning) and "group(s)" in str(x.message) for x in w)


@pytest.mark.parametrize(
    "groups",
    [
        [[500.0, 500.0]],
        [[500.0, 500.0000001]],
        [[1000.0], [999.9999999999999], [1000.0000000000002]],
        [[2.0**40, -(2.0**40), 1000.0], [1e-300, 1000.0]],
        [[0.5] * 2000, [1001.0]],
    ],
)
def test_the_check_counts_what_its_formula_says(having_warn, groups):
    ids = [g for g, xs in enumerate(groups) for _x in xs]
    amounts = [x for xs in groups for x in xs]
    r = having_warn
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        r.run(_con(ids, amounts), "duckdb")
    assert r._margin_flags["duckdb"] == _flagged(groups, 1000.0)


def test_a_group_with_no_values_is_not_flagged():
    """Its sum is NULL, which the filter drops on every engine; the check
    decides only groups with a value (`n ≥ 1`, which `check_sound` needs)."""
    c = sv.connect()
    c.put(
        "orders",
        pa.table({"customer_id": [1, 2], "amount": pa.array([None, 5000.0], pa.float64())}),
    )
    r = sv.verify(HAVING, requires={"orders": [_.amount.isnull() | (_.amount >= 0)]})
    assert r.run(c, "duckdb").to_pylist() == [{"customer_id": 2, "total": 5000.0}]
    assert "n ≥ 1" in " ".join(r._margin_checks[0]["conditions"])


AVG_HAVING = ORDERS.group_by("customer_id").aggregate(m=_.amount.mean()).filter(_.m >= 50)


def _flagged_avg(groups: list[list[float]], t: float) -> int:
    """The `AVG` check in Python's doubles (`check_sound_avg`)."""
    tiny = 2.0**-1022
    out = 0
    for xs in groups:
        n = len(xs)
        v, a = sum(xs) / n, sum(abs(x) for x in xs)
        c = (8.0 * n + 32.0) * 2.0**-53
        if not abs(v - t) > c * ((a + n * tiny) / n) or n > 2**32:
            out += 1
    return out


def test_an_avg_threshold_has_a_check():
    r = sv.verify(AVG_HAVING, requires={"orders": [_.amount.between(0, 100)]}, on_inferred="warn")
    assert len(r._margin_checks) == 1
    assert r._rows_exact is not None and all(r._rows_exact.values())
    assert (r._epsilon or {})["m"]["theorem"] == "FloatBounds.StdModel.epsilon_group_avg"
    groups = [[40.0, 60.0], [50.0, 50.0, 50.0], [10.0, 99.0], [49.0]]
    ids = [g for g, xs in enumerate(groups) for _x in xs]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        got = r.run(_con(ids, [x for xs in groups for x in xs]), "duckdb").to_pylist()
    assert r._margin_flags["duckdb"] == _flagged_avg(groups, 50.0) == 2
    assert sorted(row["customer_id"] for row in got) == [0, 1, 2]


READINGS = ibis.table({"sensor_id": "int64", "value": "float64"}, name="readings")
ABOVE_AVG = READINGS.mutate(m=_.value.mean().over(group_by="sensor_id")).filter(_.value > _.m)


@pytest.mark.parametrize("engine", ["duckdb", pytest.param("polars", marks=pytest.mark.slow)])
def test_a_row_against_its_partitions_mean(engine):
    """`x > AVG(x) OVER (PARTITION BY k)`: per row, the partition's mean
    against the row's value, with the partition's bound."""
    r = sv.verify(ABOVE_AVG, requires={"readings": [_.value.between(0, 100)]})
    assert r._margin_checks and r._rows_exact is not None and all(r._rows_exact.values())
    far = sv.connect()
    far.put("readings", pa.table({"sensor_id": [1, 1, 2, 2], "value": [10.0, 30.0, 5.0, 7.0]}))
    got = sorted(r.run(far, engine).to_pylist(), key=lambda row: row["sensor_id"])
    assert got == [
        {"sensor_id": 1, "value": 30.0, "m": 20.0},
        {"sensor_id": 2, "value": 7.0, "m": 6.0},
    ]
    # 20 is its partition's mean exactly: the engine's mean may fall either side.
    near = sv.connect()
    near.put("readings", pa.table({"sensor_id": [1, 1, 1], "value": [10.0, 20.0, 30.0]}))
    with pytest.raises(PreconditionError, match=r"1 row\(s\) have m within its bound"):
        r.run(near, engine)


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
@pytest.mark.parametrize("fn", ["sum", "avg"])
@pytest.mark.parametrize("over", ["PARTITION BY k", ""])
def test_a_partitions_sum_against_a_constant(over, fn, semantics):
    """`w > 0.5` keeps a partition by the engine's sum, as `x > w` does (#6684)."""
    r = sv.verify(
        f"SELECT k, x FROM (SELECT k, x, {fn}(x) OVER ({over}) AS w FROM t) WHERE w > 0.5",
        tables={"t": {"k": "BIGINT", "x": "DOUBLE"}},
        requires={"t": ["x IS NULL OR x BETWEEN -100 AND 100"]},
        semantics=semantics,
    )
    assert r.verdict != sv.Verdict.UNPROVED and len(r._margin_checks) == 1

    def run(xs: list[float | None]) -> list[dict]:
        return r.run(_k_x(xs), "duckdb").to_pylist()

    assert len(run([2.0, 3.0, None])) == 3
    assert run([0.125, 0.25]) == run([None, None]) == run([]) == []
    # The mean and the sum of these are above 0.5, by less than their bound.
    n = 1 if fn == "sum" else 3
    with pytest.raises(PreconditionError, match="within its bound of the threshold 0.5"):
        run([0.5 * n, 2.0**-54, 2.0**-54])


def _k_x_table(xs: list[float | None]) -> pa.Table:
    return pa.table({"k": pa.array([1] * len(xs), pa.int64()), "x": pa.array(xs, "f8")})


def _k_x(xs: list[float | None]) -> sv.engine.Connection:
    con = sv.connect("duckdb")
    con.put("t", _k_x_table(xs))
    return con


INF, NAN = float("inf"), float("nan")
K_X = {"t": {"k": "BIGINT", "x": "DOUBLE"}}
GROUPED = "SELECT k, {fn}(x) AS w FROM t GROUP BY k HAVING {fn}(x) > 0.5"
WINDOWED = "SELECT k, x FROM (SELECT k, x, {fn}(x) OVER (PARTITION BY k) AS w FROM t) WHERE {cond}"


def _native_or_stop(q: str, xs: list[float | None]) -> str:
    """What a run under DuckDB's semantics does on one partition of `xs`: it returns DuckDB's own
    rows, or stops at the check."""
    con = duckdb.connect()
    con.register("t", _k_x_table(xs))
    r = sv.verify(q, tables=K_X, semantics="duckdb")
    assert len(r._margin_checks) == 1
    try:
        got = [tuple(row.values()) for row in r.run(_k_x(xs), "duckdb").to_pylist()]
    except PreconditionError as e:
        assert "or hold an infinity or a NaN in the" in str(e)
        return "stops"
    assert sorted(map(repr, got)) == sorted(map(repr, con.execute(q).fetchall()))
    return "runs"


@pytest.mark.parametrize("fn", ["sum", "avg"])
@pytest.mark.parametrize(
    ("xs", "const", "col"),
    [
        ([1.0, 3.0], "runs", {"sum": "runs", "avg": "runs"}),
        (
            [0.5, 2.0**-54, 2.0**-54],
            {"sum": "stops", "avg": "runs"},
            {"sum": "stops", "avg": "runs"},
        ),
        ([1.0, 1.0], "runs", {"sum": "runs", "avg": "stops"}),
        ([INF, 1.0], "runs", "stops"),
        ([-INF, 1.0], "stops", "stops"),
        ([INF, -INF], "stops", "stops"),
        ([NAN, 1.0], "runs", "stops"),
        ([NAN, INF], "runs", "runs"),
        ([None, None], "runs", "runs"),
        ([], "runs", "runs"),
    ],
)
def test_a_partitions_sum_under_duckdbs_semantics_reads_through_its_finish(fn, xs, const, col):
    """DuckDB's sum ends in a `CASE` on the partition's extremes (#341), and the check reads the sum
    inside it. A partition that holds an infinity or a NaN may stop, never by an error of DuckDB's
    own and never with other rows, and a window's sum does as a group's (ruling 667 H)."""

    def of(want):
        return want[fn] if isinstance(want, dict) else want

    assert _native_or_stop(GROUPED.format(fn=fn), xs) == of(const)
    assert _native_or_stop(WINDOWED.format(fn=fn, cond="w > 0.5"), xs) == of(const)
    assert _native_or_stop(WINDOWED.format(fn=fn, cond="x > w"), xs) == of(col)


def test_warn_keeps_a_partition_with_an_infinity():
    q = WINDOWED.format(fn="sum", cond="x > w")
    r = sv.verify(q, tables=K_X, semantics="duckdb", on_inferred="warn")
    with pytest.warns(InferredWarning, match="hold an infinity or a NaN"):
        got = r.run(_k_x([INF, 1.0]), "duckdb").to_pylist()
    con = duckdb.connect()
    con.register("t", _k_x_table([INF, 1.0]))
    assert [tuple(row.values()) for row in got] == con.execute(q).fetchall()


def test_a_case_on_another_column_is_no_finish():
    """The reader takes a `CASE` whose conditions read that window's extremes alone: on the row's
    own `x` it gives another value per row."""
    q = (
        "SELECT k, x FROM (SELECT k, x, CASE WHEN {} = 7.0 THEN 0.0 ELSE s END AS w FROM "
        "(SELECT k, x, sum(x) OVER (PARTITION BY k) AS s, max(x) OVER ({}) AS m FROM t)) "
        "WHERE w > 0.5"
    )

    def checks(cond: str, over: str = "PARTITION BY k") -> int:
        r = sv.verify(
            q.format(cond, over),
            tables={"t": {"k": "BIGINT", "x": "DOUBLE"}},
            requires={"t": ["x BETWEEN -100 AND 100"]},
        )
        return len(r._margin_checks)

    assert checks("m") == 1
    assert checks("x") == checks("s") == checks("m", "") == 0


def test_a_running_sum_against_a_constant_has_no_check():
    """Its frame isn't the partition, so nothing bounds each row's sum (ruling 667 F)."""
    r = sv.verify(
        "SELECT k, x FROM (SELECT k, x, sum(x) OVER (PARTITION BY k ORDER BY i) AS w FROM t) "
        "WHERE w > 0.5",
        tables={"t": {"k": "BIGINT", "i": "BIGINT", "x": "DOUBLE"}},
        requires={"t": ["x BETWEEN -100 AND 100", "i IS NOT NULL", sv.unique("i")]},
    )
    assert not r._margin_checks and r.route("duckdb").refused


def test_an_input_not_pinned_to_a_version_warns_or_refuses(having, tmp_path):
    """The check and the plan read their inputs twice: an Arrow table, a
    resident table or a Delta/Iceberg scan at one version reads the same rows;
    a file scan without a version warns, and a rerun requirement
    refuses it."""
    import pyarrow.parquet as pq

    from sverify._scan import Scan

    rows = pa.table({"customer_id": [1, 2], "amount": [600.0, 5000.0]})
    path = tmp_path / "orders.parquet"
    pq.write_table(rows, path)
    c = sv.connect()
    c.put("orders", Scan((str(path),), rows.schema, None, None, "orders.parquet"))
    with pytest.warns(InferredWarning, match="not pinned to one version"):
        assert having.run(c, "duckdb").to_pylist() == [{"customer_id": 2, "total": 5000.0}]
    with pytest.raises(PreconditionError, match="not pinned to one version"):
        having.run(c, "duckdb", reproducible=sv.equivalent(floats="plan"))
    # The same files at a version: no warning.
    c.put("orders", Scan((str(path),), rows.schema, None, None, "orders@v3"))
    with warnings.catch_warnings():
        warnings.simplefilter("error", InferredWarning)
        having.run(c, "duckdb")


@pytest.mark.parametrize(
    "query",
    [
        "SELECT k, sum(f) AS s FROM t GROUP BY k HAVING sum(f) > 1",
        "SELECT k, avg(f) AS s FROM t GROUP BY k HAVING avg(f) < 3",
    ],
)
def test_the_margin_check_sees_through_the_finish_of_duckdbs_sum_and_avg(query):
    """Under `semantics="duckdb"` a double `SUM` or `AVG` is a guarded sum and the extremes,
    finished by a `CASE` that the threshold reads (#341). The check still covers it (#929): the
    `CASE` reads exact columns and ends in the sum or a constant."""
    t = ibis.table({"k": "int64", "f": "float64"}, name="t")
    r = sv.verify(
        sv.sql(query, tables={"t": t}, semantics="duckdb"),
        requires={"t": [_.f.between(-1e300, 1e300)]},
    )
    assert r.verdict != sv.Verdict.UNPROVED
    assert len(r._margin_checks) == 1
    assert r._rows_exact is not None and all(r._rows_exact.values())


# -- open choices below the sum (#1608) -----------------------------------------

TOP = (
    ORDERS.order_by("amount")
    .limit(4)
    .group_by("customer_id")
    .aggregate(total=_.amount.sum())
    .filter(_.total > 1000)
)


COUNT = TOP.aggregate(k=TOP.total.count())


def _open_site(engine: str) -> sv.Report:
    """A report whose margin check counts groups over a `LIMIT` below the sum,
    as if the check had been written for `engine`."""
    r = sv.verify(TOP, requires=REQUIRES, on_inferred="off")
    check = sv.verify(COUNT, requires=REQUIRES, on_inferred="off")
    assert check.internal_plan is not None
    r._margin_checks = [
        {"plan": json.loads(check.internal_plan), "engines": {engine: {"message": "{k} flagged"}}}
    ]
    r.deterministic = False
    return r


def test_duckdb_writes_both_statements_with_the_ordinal_and_neither_warns():
    """DuckDB's runner writes `rows="sequence"` for the run and the check, so
    they pick the same tied rows: no warning and no refusal."""
    from sverify.sql import to_sql
    from sverify_duckdb.dialect import DUCKDB

    r = _open_site("duckdb")
    plan = r._margin_checks[0]["plan"]
    assert "rowid" in to_sql(plan, DUCKDB)
    con = _con([1, 1, 2, 2, 3], [10.0, 20.0, 30.0, 40.0, 50.0])
    with warnings.catch_warnings():
        warnings.simplefilter("error", InferredWarning)
        assert r._check_margins(con, "duckdb", "duckdb") == 0


def test_a_run_keeps_the_ordinal_for_a_margin_check_over_open_choices(monkeypatch):
    """The margin check is a statement of its own: over a `LIMIT` below the sum
    it reads the run's tied rows only through the ordinal where it reads no
    table with the run (a check that sums no aggregate's input, as here, or a
    window's), so DuckDB's run keeps it, and the route says why (ruling 300
    Q4)."""
    from sverify import report as report_module

    bounded = {"orders": [_.amount.between(0, 1e6)]}
    r = sv.verify(TOP, requires=bounded, on_inferred="off")
    check = sv.verify(COUNT, requires=bounded, on_inferred="off")
    assert r.verdict == sv.Verdict.PROVED and check.internal_plan is not None
    r._margin_checks = [
        {"plan": json.loads(check.internal_plan), "engines": {"duckdb": {"message": "{k} flagged"}}}
    ]
    r.deterministic = False
    seen: list = []
    real = report_module._run_plan

    def spy(*args, **kw):
        seen.append(kw.get("rows"))
        return real(*args, **kw)

    monkeypatch.setattr(report_module, "_run_plan", spy)
    r.run(_con([1, 1, 2, 2, 3], [10.0, 20.0, 30.0, 40.0, 50.0]), "duckdb")
    assert seen == [None]
    assert any("margin check evaluates a LIMIT" in w for w in r.routes["duckdb"].warnings)


# -- a shared input (#2792) --------------------------------------------------

TIES = ibis.table({"id": "int64", "k": "int64", "g": "int64", "x": "float64"}, name="t")
BOUNDED = {"t": [_.x.notnull(), _.x.between(-10.0, 10.0)]}


def _top(threshold: float):
    """A sum per group over the first 6 rows by `k`, whose ties the `LIMIT` splits."""
    top = TIES.order_by("k").limit(6)
    a = top.group_by("g").aggregate(s=top.x.sum())
    return a.filter(a.s > threshold)


def _tied(n: int = 9) -> pa.Table:
    """Rows tied on `k` agree on `g` and `x`, shuffled: any choice of tied rows
    gives the same groups, so a run with the ordinal and one without agree."""
    rows = [(i, 0, 1, 2.5) for i in range(4)] + [(4 + i, 1, 2, 5.0) for i in range(4)]
    rows += [(8 + i, 2, 3, 9.0) for i in range(n - 8)]
    rows = [rows[(i * 5) % len(rows)] for i in range(len(rows))]
    return pa.table({c: [r[j] for r in rows] for j, c in enumerate(("id", "k", "g", "x"))})


def _written(r: sv.Report) -> str:
    assert r.internal_plan is not None
    return written_plan(r.internal_plan)


def _run(r: sv.Report, engine: str, monkeypatch, *, shared: bool):
    """The rows of `r.run` on `engine`, or the error it raises; with the input
    shared, or as the run was before #2792 (the ordinal for the check)."""
    from sverify.report import Report

    con = sv.connect(engine)
    con.put("t", _tied())
    with monkeypatch.context() as m:
        if not shared:
            m.setattr(Report, "_share_margins", lambda *a, **k: None)
        try:
            with warnings.catch_warnings():
                # `on_inferred="warn"` warns of the flags, which the result counts.
                warnings.simplefilter("ignore", InferredWarning)
                out = r.run(con)
        except PreconditionError as e:
            return type(e), r._margin_flags.get(engine)
    assert set(con._tables) == {"t"}
    return sorted(out.to_pylist(), key=str), r._margin_flags.get(engine)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("on_inferred", ["error", "warn"])
@pytest.mark.parametrize("threshold", [4.0, 10.0])
def test_a_shared_input_gives_the_ordinals_verdicts_on_ties(
    engine, on_inferred, threshold, monkeypatch
):
    """With the check's input run once into a table, the check and the run give
    what they gave with the ordinal: far from the threshold the same groups,
    at it (both sums are exactly 10) the same flags, raised or counted."""
    r = sv.verify(_top(threshold), requires=BOUNDED, on_inferred=on_inferred)
    assert r.verdict == sv.Verdict.PROVED and r._margin_choices(engine) == "a LIMIT"
    got = _run(r, engine, monkeypatch, shared=True)
    assert got == _run(r, engine, monkeypatch, shared=False)
    if threshold == 10.0:
        assert got[0] is PreconditionError if on_inferred == "error" else got[1] == 2
    else:
        assert got[0] == [{"g": 1, "s": 10.0}, {"g": 2, "s": 10.0}]


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_shared_input_runs_once_and_the_run_reads_it_without_the_ordinal(engine, monkeypatch):
    """The check's input runs once, then the run reads its table with every
    check of its expressions (no marks, not guard-free) and no ordinal; the
    route gives no reason to keep it, and the table is dropped after."""
    from sverify import report as report_module

    r = sv.verify(_top(4.0), requires=BOUNDED)
    seen: list = []
    real = report_module._run_plan

    def spy(con, plan, engine=None, **kw):
        seen.append((kw.get("rows"), "__sverify_margin_" in plan, kw.get("unchecked")))
        return real(con, plan, engine, **kw)

    monkeypatch.setattr(report_module, "_run_plan", spy)
    monkeypatch.setattr(
        report_module, "run_guard_free", lambda *a, **k: pytest.fail("guard-free run")
    )
    con = sv.connect(engine)
    con.put("t", _tied())
    r.run(con)
    assert seen == [("multiset", False, None), ("multiset", True, None)]
    assert not any("margin check" in w for w in r.routes[engine].warnings)
    assert set(con._tables) == {"t"}


def test_an_input_is_shared_only_where_the_run_aggregates_it():
    """`share` finds the check's input below the run's aggregates; a check
    whose plan sums no aggregate's input (a window's) has none, and neither has
    a run whose plan holds no aggregate over it."""
    from sverify._margin_input import share

    r = sv.verify(_top(4.0), requires=BOUNDED)
    plan = _written(r)
    got = share(plan, r._margin_checks)
    assert got is not None and len(got.inputs) == 1
    assert share(plan, [{"plan": json.loads(_written(sv.verify(COUNT)))}]) is None
    other = _written(sv.verify(TIES.group_by("g").aggregate(s=_.x.sum())))
    assert share(other, r._margin_checks) is None


def test_a_shared_input_whose_columns_change_kind_is_not_shared():
    """A table whose columns come back as other kinds than the input's (an
    engine that widened a type) is not read: `fill` says so, and the run
    keeps the ordinal."""
    from sverify._margin_input import share

    r = sv.verify(_top(4.0), requires=BOUNDED)
    got = share(_written(r), r._margin_checks)
    assert got is not None
    con = sv.connect()
    wrong = pa.table({c: pa.array(["a"]) for c in ("id", "k", "g", "x")})
    assert not got.fill(con, lambda plan: wrong)
    assert set(con._tables) == set()


def test_a_margin_site_over_a_limit_is_refused_where_the_runner_leaves_ties_open(monkeypatch):
    """Spark writes `rows="multiset"`: the check and the run each pick their own
    rows below the sum, so the run is refused before it starts, and warned
    about under `on_inferred="warn"` (the check's own run is stubbed here)."""
    if _plugins.find("spark") is None:
        pytest.skip("Spark is not installed")
    r = _open_site("spark")
    con = _con([1], [1.0])
    with pytest.raises(
        PreconditionError, match=r"each evaluate a LIMIT.*declare an order key unique"
    ):
        r._check_margins(con, None, "spark")
    monkeypatch.setattr("sverify.report.run_plan", lambda *a, **k: pa.table({"k": [0]}))
    r._on_inferred = "warn"
    with pytest.warns(InferredWarning, match="may miss groups"):
        assert r._check_margins(con, None, "spark") == 0


def test_a_report_read_back_from_json_keeps_its_run_time_checks(having):
    """#1863: `to_json` writes what a run checks on the data and `from_json`
    reads it back, so the report prints the same `checks at run time` lines."""
    back = sv.Report.from_json(having.to_json())
    assert back._margin_checks == having._margin_checks != []
    assert str(back) == str(having)


# -- what the check sums must be the reference's values (#5214) -----------------------------

NESTED = ibis.table({"r": "!int64", "g": "!int64", "x": "!float64"}, name="t")
INNER = NESTED.group_by("r", "g").aggregate(s=NESTED.x.sum())
SCALED = NESTED.mutate(y=NESTED.x * 2.0)
MEANS = NESTED.group_by("r", "g").aggregate(s=NESTED.x.mean())
JOINED = INNER.join(ibis.table({"r": "!int64"}, name="u"), "r")
NESTED_REQUIRES = {"t": [_.x.between(-1e17, 1e17), sv.max_rows(1000)]}


def _nested_connection():
    con = sv.connect()
    kinds = {"r": pa.int64(), "g": pa.int64(), "x": pa.float64()}
    rows = {"r": [1] * 4, "g": [1] * 4, "x": [1e16, -0.25, 1.0, -1e16]}
    schema = pa.schema([pa.field(c, k, nullable=False) for c, k in kinds.items()])
    con.put("t", pa.table(rows, schema=schema))
    return con


@pytest.mark.parametrize(
    "query",
    [
        INNER.group_by("g").aggregate(v=INNER.s.mean()),
        MEANS.group_by("g").aggregate(v=MEANS.s.sum()),
        JOINED.group_by("g").aggregate(v=JOINED.s.sum()),
        INNER.mutate(v=INNER.s.sum().over(group_by=INNER.g)),
    ],
    ids=["mean-of-sums", "sum-of-means", "join-between", "window"],
)
@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
def test_a_threshold_the_nested_check_does_not_cover_is_refused(query, engine):
    """The check reaches the innermost values through sums of sums only (#5223). Over any other
    value of the engine's own it would bound the outer additions alone, and pass where the
    engine's inner sum is 0 and the exact one 0.75 (#5214)."""
    pytest.importorskip(f"sverify_{engine}")
    report = sv.verify(query.filter(query.v > 0.5).select("g"), requires=NESTED_REQUIRES)
    route = report.route(engine)
    assert route.refused and "sort on a double" in route.why


def test_no_bound_is_proved_after_a_threshold_the_check_does_not_decide():
    """#5219: a maximum is the same double on every engine, but after a threshold on a mean of
    sums the engine may keep other groups. The bound counts as proved after a threshold that the
    margin check decides, on a plain sum or a sum of sums."""
    inner = NESTED.group_by("r", "g").aggregate(s=NESTED.x.sum(), top=NESTED.x.max())
    nested = inner.group_by("g").aggregate(v=inner.s.sum(), top=inner.top.max())
    means = inner.group_by("g").aggregate(v=inner.s.mean(), top=inner.top.max())
    plain = NESTED.group_by("g").aggregate(v=NESTED.x.sum(), top=NESTED.x.max())

    def proved(q):
        eps = sv.verify(q.filter(q.v > 0.5).select("g", "top"), requires=NESTED_REQUIRES)._epsilon
        assert eps is not None and eps["top"]["bounds"]["abs"]["value"] == 0
        return eps["top"]["bounds"]["abs"]["proved"]

    assert proved(plain) and proved(nested) and not proved(means)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_threshold_on_a_sum_of_exact_products_keeps_its_check(engine):
    """A product of stored values is one double on every engine, so the check stands: it flags
    this group, whose sum is near the threshold, and passes one far from it."""
    pytest.importorskip(engine)
    totals = SCALED.group_by("g").aggregate(v=SCALED.y.sum())
    near = sv.verify(totals.filter(totals.v > 0.5).select("g"), requires=NESTED_REQUIRES)
    assert not near.route(engine).refused
    with pytest.raises(sv.errors.PreconditionError):
        near.run(_nested_connection(), engine)
    far = sv.verify(totals.filter(totals.v < 1e6).select("g"), requires=NESTED_REQUIRES)
    assert far.run(_nested_connection(), engine).to_pylist() == [{"g": 1}]


# -- the condition is named wherever the plan is handed out (#5208) -------------------------


def test_the_outputs_that_run_without_the_check_name_it(having):
    """`Report.run` checks the margin on the data; the SQL and the Substrait plan leave it to
    whoever runs them, so they say so."""
    from sverify.substrait_export import read

    label = having._margin_checks[0]["label"]
    assert f"  before it runs: {label}" in str(having).splitlines()
    sql = having.to_sql("duckdb")
    note, assumed, rest = sql.split("\n", 2)  # its sum is assumed to stay finite, too (#6944)
    assert note.startswith("-- the proof holds where ") and label in note
    assert "stays finite on finite inputs (over orders); this query may return rows" in assumed
    assert note.endswith("(report.run and node.refresh do, on DuckDB, Polars, Spark)")
    assert not rest.startswith("--")
    con = _con([1, 1, 2], [600.0, 600.0, 1.0])
    want = having.run(con, "duckdb").to_pylist()
    raw = duckdb.connect()
    raw.register("orders", con.get("orders"))
    assert raw.sql(sql).to_arrow_table().to_pylist() == want

    [chk] = read(having.to_substrait()).manifest["run_checks"]["margin"]
    assert (chk["label"], chk["column"]) == (label, "total")
    assert chk["threshold"] == having._margin_checks[0]["threshold"] and chk["conditions"]


def test_a_comment_stays_one_line_whatever_the_column_is_called():
    t = ibis.table({"g": "!int64", "x": "!float64"}, name="t")
    name = "v\nDROP TABLE t; --"
    q = t.group_by("g").aggregate(t.x.sum().name(name))
    report = sv.verify(q.filter(q[name] > 0.5), requires={"t": [_.x.between(-10, 10)]})
    assert report._margin_checks
    note, sql = report.to_sql("duckdb").split("\n", 1)
    assert note.startswith("-- ") and note.endswith("on DuckDB, Polars, Spark)")
    assert sql.startswith(("SELECT", "WITH"))
    whole = " ".join(report._margin_checks[0]["label"].split())
    assert f"  before it runs: {whole}" in str(report).splitlines()
    assert f"> ℹ️ checked before each run: {whole}" in report._repr_markdown_().splitlines()


@sv.transform(requires={"t": [_.amount.between(-1e6, 1e6)]})
def _big(t):
    return t.group_by("customer_id").aggregate(total=t.amount.sum()).filter(_.total > 1000)


@sv.transform(ensures=[_.customer_id.notnull()], on_unproved="warn")
def _known(t):
    return t.filter(t.customer_id.notnull())


def test_a_nodes_sql_names_a_threshold_of_an_earlier_step():
    """`node.to_sql()` writes the whole stage. The last transform's report reads the step
    before it as a table and has no check, so the stage's own report names the threshold,
    as a refresh checks it."""
    from sverify.io import StaticSource

    data = pa.table({"customer_id": [1, 1, 2], "amount": [600.0, 600.0, 1.0]})
    node = StaticSource(data, name="orders").pipe(_big).pipe(_known)
    assert node.report is not None and not node.report._margin_checks
    sql = node.to_sql("duckdb")
    assert sql.count("-- the proof holds where ") == 1 and sql.startswith("-- ")
    alone = StaticSource(data, name="orders").pipe(_big)
    assert alone.to_sql("duckdb").splitlines()[0].startswith("-- the proof holds where total ")


def test_a_plan_without_a_threshold_says_nothing():
    t = ibis.table({"g": "!int64", "x": "!float64"}, name="t")
    report = sv.verify(t.group_by("g").aggregate(v=t.x.max()))
    assert "before it runs" not in str(report) and not report.to_sql("duckdb").startswith("--")


# -- a sum of sums (#5223, ruling 524) ------------------------------------------------------

LEAF = ibis.table({"a": "!int64", "b": "!int64", "c": "!int64", "x": "float64"}, name="t")
ENGINES = ["duckdb", "polars", pytest.param("spark", marks=pytest.mark.slow)]


def _levels(depth: int):
    """`SUM(x)` by `(a, b, c)`, summed `depth - 1` times more, up to one row per `a`."""
    keys = ["a", "b", "c"][:depth]
    q = LEAF.group_by(*keys).aggregate(v=LEAF.x.sum())
    while len(keys) > 1:
        keys = keys[:-1]
        q = q.group_by(*keys).aggregate(v=q.v.sum())
    return q


def _leaf_connection(rows):
    schema = pa.schema(
        [pa.field(k, pa.int64(), nullable=False) for k in "abc"] + [pa.field("x", pa.float64())]
    )
    con = sv.connect()
    con.put("t", pa.table([list(c) for c in zip(*rows, strict=True)], schema=schema))
    return con


#: Quarters, which every order adds exactly; group `a = 2` has no value at all, and
#: `(1, 2)` has a sum over an innermost group without one.
LEAVES = [
    (1, 1, 1, 0.25),
    (1, 1, 1, -4.0),
    (1, 1, 2, 7.5),
    (1, 2, 1, None),
    (1, 2, 2, 100.0),
    (2, 1, 1, None),
    (2, 2, 1, None),
]
LEAF_REQUIRES = {"t": [_.x.isnull() | _.x.between(-1e6, 1e6), sv.max_rows(1000)]}


def _by_hand(a: int, depth: int) -> tuple[float | None, int, float | None]:
    """The check's three columns for the group `a`, from the leaves: the sum, the weight (a
    plain sum's count, and `Σ (w + 3)` a level up) and the sum of the magnitudes."""

    def weigh(rows, level):
        if level == depth:
            return sum(x is not None for *_k, x in rows)
        keys = dict.fromkeys(r[level] for r in rows)
        return sum(weigh([r for r in rows if r[level] == k], level + 1) + 3 for k in keys)

    rows = [r for r in LEAVES if r[0] == a]
    xs = [r[3] for r in rows if r[3] is not None]
    weight = weigh(rows, 1)
    return (sum(xs), weight, sum(map(abs, xs))) if xs else (None, weight, None)


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("depth", [1, 2, 3])
def test_the_checks_columns_are_the_leaves_sum_weight_and_magnitudes(depth, engine):
    pytest.importorskip(f"sverify_{engine}")
    q = _levels(depth)
    report = sv.verify(q.filter(q.v > 1000), requires=LEAF_REQUIRES, on_inferred="warn")
    [chk] = report._margin_checks
    assert ("weight" in " ".join(chk["conditions"])) is (depth > 1)
    plan = json.loads(chk["plan"]) if isinstance(chk["plan"], str) else chk["plan"]
    [root] = [r["root"] for r in plan["relations"] if "root" in r]
    body = root["input"]["aggregate"]["input"]["filter"]["input"]["project"]["input"]
    plan = {**plan, "relations": [{"root": {"input": body, "names": ["a", "v", "w", "m"]}}]}
    got = run_plan(_leaf_connection(LEAVES), written_plan(json.dumps(plan)), engine).to_pylist()
    columns = {r["a"]: (r["v"], r["w"], r["m"]) for r in got}
    assert columns == {a: _by_hand(a, depth) for a in (1, 2)}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("depth", [2, 3])
def test_a_threshold_far_from_a_sum_of_sums_runs(depth, engine):
    """A group without any value has a NULL sum: not flagged, and dropped everywhere."""
    pytest.importorskip(f"sverify_{engine}")
    q = _levels(depth)
    report = sv.verify(q.filter(q.v > 50).select("a"), requires=LEAF_REQUIRES)
    assert not report.route(engine).refused
    assert report.run(_leaf_connection(LEAVES), engine).to_pylist() == [{"a": 1}]
    at = sv.verify(q.filter(q.v > 103.75).select("a"), requires=LEAF_REQUIRES)
    with pytest.raises(PreconditionError, match="a weight above 2³²"):
        at.run(_leaf_connection(LEAVES), engine)


@pytest.mark.parametrize("engine", ENGINES)
def test_the_check_flags_a_sum_whose_inner_sums_round(engine):
    """#5214's data: the inner sum is 0 on an engine and 0.75 exactly, and the threshold 0.5."""
    pytest.importorskip(f"sverify_{engine}")
    q = INNER.group_by("g").aggregate(v=INNER.s.sum())
    report = sv.verify(q.filter(q.v > 0.5).select("g"), requires=NESTED_REQUIRES)
    assert not report.route(engine).refused
    with pytest.raises(PreconditionError, match=r"1 group\(s\)"):
        report.run(_nested_connection(), engine)


def test_a_threshold_on_the_inner_sums_needs_its_own_check():
    """Each `HAVING` is a row decision of its own: both are checked, and either may refuse."""
    inner = INNER.filter(INNER.s > 0.5)
    q = inner.group_by("g").aggregate(v=inner.s.sum())
    report = sv.verify(q.filter(q.v > -1e6).select("g"), requires=NESTED_REQUIRES)
    assert len(report._margin_checks) == 2 and not report.route("duckdb").refused
    with pytest.raises(PreconditionError):
        report.run(_nested_connection(), "duckdb")
    # A key the engine rounds keeps other groups, whatever the threshold.
    by_sum = INNER.group_by("s").aggregate(v=INNER.s.sum())
    keyed = sv.verify(by_sum.filter(by_sum.v > 1e6), requires=NESTED_REQUIRES)
    assert keyed.route("duckdb").refused


SQL_NEST = (
    "SELECT g FROM (SELECT r, g, SUM(x) AS s FROM t GROUP BY r, g) GROUP BY g HAVING SUM(s) > 0.5"
)
SQL_TABLES = {"t": {"r": "BIGINT NOT NULL", "g": "BIGINT NOT NULL", "x": "DOUBLE NOT NULL"}}
SQL_REQUIRES = {"t": ["x BETWEEN -1e17 AND 1e17", sv.max_rows(1000)]}


@pytest.mark.parametrize("engine", ENGINES)
def test_a_having_on_subtotals_in_sql_runs(engine):
    """The portable lift writes each `SUM` as one measure, so the check reaches the leaves."""
    pytest.importorskip(f"sverify_{engine}")
    report = sv.verify(SQL_NEST, tables=SQL_TABLES, requires=SQL_REQUIRES)
    [chk] = report._margin_checks
    assert "weight" in chk["label"] and not report.route(engine).refused
    with pytest.raises(PreconditionError, match="a weight above 2³²"):
        report.run(_nested_connection(), engine)


def test_a_having_on_subtotals_under_duckdbs_semantics_claims_no_portable_rows():
    """DuckDB's lift finishes each `SUM` with a `CASE` on its extremes (#341), which the nested
    check does not read. The native run rests on DuckDB's own profile and needs no check to
    clear the filter; a run that must reproduce is refused, since the sums round."""
    report = sv.verify(SQL_NEST, tables=SQL_TABLES, requires=SQL_REQUIRES, semantics="duckdb")
    assert report.route("duckdb").taken == "native"
    assert report._rows_exact is not None and report._rows_exact["duckdb"] is False
    assert not any("weight" in c["label"] for c in report._margin_checks)
    assert report.route("duckdb", reproducible=sv.equivalent()).refused


def test_a_nest_is_labelled_as_a_plain_sum():
    """What the check clears has no stronger label than the same plan over one sum."""

    def labels(q):
        report = sv.verify(q.filter(q.v > 1e6), requires=LEAF_REQUIRES)
        routed = report.route("duckdb")
        return routed.cls, routed.evidence, routed.bound_proved

    plain, nested = labels(_levels(1)), labels(_levels(2))
    order = {None: 0, "tested": 1, "proved": 2}
    assert plain[0] == nested[0]
    assert order[nested[1]] <= order[plain[1]] and bool(nested[2]) <= bool(plain[2])
