"""A refresh runs the margin check of a filter on a double sum before it stores
rows the engine computed (#5207), as `Report.run` does (`test_margin.py`).

The values of group 1 add up to 0.75 exactly. Added in the order below, an
engine gives 0.0 or -0.25 and drops the group from `HAVING SUM(x) > 0.5`.
"""

from __future__ import annotations

import sys
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify import _linear, incremental
from sverify._retention import RetentionReport
from sverify.contracts import _computes_doubles
from sverify.errors import PreconditionError, UnsupportedError

pytest.importorskip("deltalake")

from deltalake import DeltaTable, write_deltalake

from sverify.io import DeltaSink, DeltaSource
from sverify.routes import RouteError

SCHEMA = pa.schema(
    [
        pa.field("r", pa.int64(), nullable=False),
        pa.field("g", pa.int64(), nullable=False),
        pa.field("x", pa.float64(), nullable=False),
    ]
)
NEAR = [(1, 1, 1e16), (1, 1, -0.25), (1, 1, 1.0), (1, 1, -1e16)]
FAR = [(1, 2, 5.0), (1, 3, 0.25)]
REQUIRES = [_.x.between(-1e17, 1e17), sv.max_rows(1000)]
SUMS = [_.s.between(-1e21, 1e21), sv.max_rows(1000)]


def _kept(t: ibis.Table) -> ibis.Table:
    return t.group_by("g").aggregate(s=t.x.sum()).filter(_.s > 0.5).select("g")


def _limit(t: ibis.Table) -> ibis.Table:
    return _kept(t).order_by("g").limit(5)


def _rank(t: ibis.Table) -> ibis.Table:
    return _kept(t).mutate(k=ibis.row_number().over(order_by="g"))


def _distinct(t: ibis.Table) -> ibis.Table:
    return t.group_by("g").aggregate(s=t.x.sum(), u=t.r.nunique()).filter(_.s > 0.5).drop("s")


def _by_row(t: ibis.Table) -> ibis.Table:
    return t.group_by(["r", "g"]).aggregate(s=t.x.sum()).filter(_.s > 0.5).drop("s")


def _by_row_sums(t: ibis.Table) -> ibis.Table:
    return t.group_by(["r", "g"]).aggregate(s=t.x.sum())


def _nested(s: ibis.Table) -> ibis.Table:
    return s.group_by("g").aggregate(v=s.s.sum()).filter(_.v > 0.5).select("g")


def _sum_of_sums(t: ibis.Table) -> ibis.Table:
    return _nested(_by_row_sums(t))


def _positive_rows(t: ibis.Table) -> ibis.Table:
    return t.filter(t.r > 0)


def _count(kept: ibis.Table) -> ibis.Table:
    return kept.group_by("g").aggregate(n=kept.count()).order_by("g").limit(5)


SHAPES = {
    "limit": [_limit],
    "rank": [_rank],
    "distinct": [_distinct],
    "fused": [_by_row, _count],
    "over a fused step": [_positive_rows, _limit],
    "sum of sums": [_sum_of_sums],
}
"""Recompute and diff (twice), touched groups, a filter in a transform fused
under the node's own, a filter whose check reads a result that the node
computes itself, which only the fused query's own report checks, and a sum of
double sums (#5223), whose check reaches the innermost values."""


def _put(path, rows):
    table = pa.table({n: [r[i] for r in rows] for i, n in enumerate(SCHEMA.names)}, schema=SCHEMA)
    feed = {"delta.enableChangeDataFeed": "true"}
    write_deltalake(path, table, mode="append", configuration=feed)


def _node(tmp_path, steps, **options):
    first, *rest = steps
    if first is _positive_rows:  # the next step's sum needs the bounds too
        options["ensures"] = REQUIRES
    if first is _by_row_sums:
        options["ensures"] = SUMS
    node = DeltaSource(str(tmp_path / "t"), name="t").pipe(
        sv.transform(requires=REQUIRES, **options)(first)
    )
    for step in rest:
        bounds = {_positive_rows: REQUIRES, _by_row_sums: SUMS}.get(first, [])
        node = node.pipe(sv.transform(requires=bounds)(step))
    return node.write(DeltaSink(str(tmp_path / "out")))


def _groups(tmp_path) -> list[int]:
    return sorted(DeltaTable(str(tmp_path / "out")).to_pyarrow_table().column("g").to_pylist())


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("shape", SHAPES)
def test_a_sum_near_the_threshold_stops_the_refresh(tmp_path, shape, engine):
    _put(str(tmp_path / "t"), FAR)
    node = _node(tmp_path, SHAPES[shape])
    node.refresh(engine=engine)
    assert _groups(tmp_path) == [2]
    version = DeltaTable(str(tmp_path / "out")).version()

    _put(str(tmp_path / "t"), NEAR)
    for job in (node, _node(tmp_path, SHAPES[shape])):  # the running job, and a restart
        with pytest.raises(PreconditionError, match=r"within its bound of the threshold 0\.5"):
            job.refresh(engine=engine)
        assert DeltaTable(str(tmp_path / "out")).version() == version

    # Away from the threshold again, the same job goes on.
    _put(str(tmp_path / "t"), [(1, 1, 1e6)])
    node.refresh(engine=engine)
    assert _groups(tmp_path) == [1, 2]


@pytest.mark.parametrize(
    ("engine", "on"), [*((e, e.upper()) for e in PROFILED), ("spark", "session")]
)
def test_a_refresh_makes_the_check_however_its_engine_is_named(tmp_path, engine, on):
    """In capitals, or by a Spark session (#6016, where `Report.run` made none)."""
    if engine == "spark":
        from spark_session import needs_jvm, session

        needs_jvm()
        on = session() if on == "session" else on
    _put(str(tmp_path / "t"), FAR)
    node = _node(tmp_path, [_limit])
    node.refresh(engine=on)
    _put(str(tmp_path / "t"), NEAR)
    with pytest.raises(PreconditionError, match=r"within its bound of the threshold 0\.5"):
        node.refresh(engine=on)
    assert _groups(tmp_path) == [2]


def test_a_sum_of_sums_has_no_exact_state(tmp_path):
    """With a state per group the outer sum would be exact over inner sums that the engine
    rounds, and the check would be skipped (`_reads_exact`)."""
    _put(str(tmp_path / "t"), FAR)
    node = _node(tmp_path, [_sum_of_sums])
    node.refresh()
    assert node._stage is not None and node._stage.view.linear is None
    assert node._stage.view.margins


def test_a_sum_over_a_fused_steps_rounded_sums_is_refused(tmp_path):
    """The stage reads the fused step as one fixed table, which rounded sums are not (ruling
    492, B3): the refusal names the step and the sink that fixes it, and nothing is stored."""
    _put(str(tmp_path / "t"), FAR)
    with pytest.raises(RouteError, match="a rerun must give the same _by_row_sums, exactly"):
        _node(tmp_path, [_by_row_sums, _nested]).refresh()
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("shape", SHAPES)
def test_a_first_refresh_stores_nothing(tmp_path, shape):
    _put(str(tmp_path / "t"), NEAR + FAR)
    with pytest.raises(PreconditionError, match="Nothing was stored"):
        _node(tmp_path, SHAPES[shape]).refresh()
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("options", [{"on_inferred": "warn"}, {}])
def test_a_sink_stores_no_flagged_group_whatever_was_asked(tmp_path, options):
    """`on_inferred="warn"` lets a run keep the group. A sink's rows are what a
    rerun must reproduce (ruling 521, H3), and the error suggests no `warn`."""
    _put(str(tmp_path / "t"), FAR + NEAR)
    with pytest.raises(PreconditionError, match="Nothing was stored") as e:
        _node(tmp_path, [_limit], **options).refresh()
    assert "on_inferred" not in str(e.value)
    assert "a sink of its own, which keeps exact sums" in str(e.value)
    assert not (tmp_path / "out").exists()


def test_a_check_the_view_cannot_run_is_not_skipped(tmp_path, monkeypatch):
    """A margin check that reads a table the view doesn't read refuses the node."""
    monkeypatch.setattr(incremental, "_margin_reads", lambda report: {"elsewhere"})
    _put(str(tmp_path / "t"), FAR)
    with pytest.raises(UnsupportedError, match="reads elsewhere, which the node doesn't read"):
        _node(tmp_path, [_limit]).refresh()
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("policy", ["hold", "quarantine"])
def test_a_policy_keeps_the_check_and_the_refresh(tmp_path, policy, engine):
    """The source's rows are then in the engine's store, on Polars and Spark
    as parts, which the check reads as the plan does."""
    _put(str(tmp_path / "t"), FAR)
    node = _node(tmp_path, [_limit], on_violation=policy)
    node.refresh(engine=engine)
    _put(str(tmp_path / "t"), [(1, 4, 9.0)])
    node.refresh(engine=engine)
    assert _groups(tmp_path) == [2, 4]
    _put(str(tmp_path / "t"), NEAR)
    with pytest.raises(PreconditionError, match="within its bound of the threshold"):
        node.refresh(engine=engine)
    assert _groups(tmp_path) == [2, 4]


def _sums(t: ibis.Table) -> ibis.Table:
    return t.group_by("g").aggregate(s=t.x.sum())


LATER_STEPS = {
    "filter": lambda s: s.filter(s.s > 0.5).select("g").order_by("g").limit(5),
    "limit by the sum": lambda s: s.order_by([s.s.desc(), s.g]).limit(2).select("g"),
}


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("sink", [False, True])
@pytest.mark.parametrize("step", LATER_STEPS)
def test_a_later_step_does_not_read_a_rounded_sum_as_exact(tmp_path, step, sink, engine):
    """The second transform's own report takes the first one's sum for a stored
    column. The whole query's report knows that the engine rounds it."""
    _put(str(tmp_path / "t"), FAR + NEAR)
    node = (
        DeltaSource(str(tmp_path / "t"), name="t")
        .pipe(sv.transform(requires=REQUIRES, ensures=[sv.unique("g")])(_sums))
        .pipe(sv.transform(requires=[sv.unique("g")])(LATER_STEPS[step]))
    )
    if sink:
        out = DeltaSink(str(tmp_path / "out"))
        out.reproducible = None  # type: ignore[assignment]  # asks for no rerun
        node = node.write(out)
    with pytest.raises((PreconditionError, UnsupportedError), match="Nothing was stored"):
        node.refresh(engine=engine)
    assert not (tmp_path / "out").exists()


def test_which_queries_compute_a_double():
    """A step in SQL may; a column that is only read doesn't count."""
    t = ibis.table(ibis.Schema.from_pyarrow(SCHEMA), name="t")

    def computes(query, aggregates=True):
        return _computes_doubles(query.op(), aggregates)

    plain = _sums(t).filter(_.s > 0.5).select("g")
    assert computes(plain) and not computes(plain, aggregates=False)
    in_sql = sv.sql("SELECT g, sum(r) AS s FROM t GROUP BY g", tables={"t": t})
    for query in (_halves(t), _scaled(_sums(t)), in_sql):
        assert computes(query, aggregates=False)
    assert not computes(t.filter(t.x > 1))


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_the_same_sum_in_two_steps_hides_no_rounding(tmp_path, engine):
    """The last step computes the double itself that it filters on as an earlier
    step's column (reviewer B)."""

    @sv.transform(requires={"t": REQUIRES}, ensures=[sv.unique("g")])
    def sums(t):
        return _sums(t)

    @sv.transform(requires={"t": REQUIRES, "s": [sv.unique("g")]})
    def large(t, s):
        total = t.aggregate(s=t.x.sum())
        return s.filter(s.s > 0.5).select("g").cross_join(total).select("g")

    _put(str(tmp_path / "t"), NEAR)
    source = DeltaSource(str(tmp_path / "t"), name="t")
    with pytest.raises((PreconditionError, UnsupportedError), match="Nothing was stored"):
        large(source, sums(source)).refresh(engine=engine)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_the_same_quotient_in_two_steps_hides_no_rounding(tmp_path, engine):
    """As above over exact sums: the last step adds up an earlier step's
    `x / 49`, beside one of its own. Polars rounds the quotient in its own way,
    so the whole query is refused. DuckDB's is the portable one, and the whole
    query's margin check covers its sum."""
    rows, parts = [*REQUIRES, sv.unique("r")], [_.y.between(-1e17, 1e17), sv.unique("r")]

    @sv.transform(requires={"t": rows}, ensures=parts)
    def quotients(t):
        return t.select("r", y=t.x / 49)

    @sv.transform(requires={"t": rows, "q": parts})
    def large(t, q):
        both = t.join(q, "r")
        sums = both.group_by("g").aggregate(s=both.y.sum(), own=(both.x / 49).sum())
        return sums.filter(sums.s > 0.05).select("g")

    _put(str(tmp_path / "t"), [(1, 1, 5.0), (2, 2, 0.25)])
    source = DeltaSource(str(tmp_path / "t"), name="t")
    node = large(source, quotients(source))
    if engine == "polars":
        with pytest.raises(UnsupportedError, match="a double that an earlier step computes"):
            node.refresh(engine=engine)
        return
    node.refresh(engine=engine)
    assert node._stage is not None
    assert len(node._stage.view.margins) == 1
    assert node._stage.view.rows() == [(1,)]
    _put(str(tmp_path / "t"), [(3, 1, -2.55)])  # (5 - 2.55) / 49 is 0.05
    with pytest.raises(PreconditionError, match="within its bound of the threshold"):
        node.refresh(engine=engine)


def _halves(t: ibis.Table) -> ibis.Table:
    return t.group_by("g").aggregate(s=(t.x / 49).sum())


def _scaled(s: ibis.Table) -> ibis.Table:
    return s.mutate(s=s.s / 49)


def _steps(tmp_path, *steps, plain=()):
    """The steps in one node, each a transform but for those in `plain`."""
    node: Any = DeltaSource(str(tmp_path / "t"), name="t")
    for i, step in enumerate(steps):
        requires, ensures = (REQUIRES, [sv.unique("g")]) if i == 0 else ([], [])
        contract = sv.transform(requires=requires, ensures=ensures)
        node = node.pipe(step if step in plain else contract(step))
    return node


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize(
    "last",
    [lambda s: s.filter(s.s > 0.5).select("g"), lambda s: s.filter(2 * s.s > 1).select("g")],
    ids=["s", "2 * s"],
)
def test_a_later_step_reads_an_exact_sum(tmp_path, last, engine):
    """The store keeps the sum of the whole query exactly, and the last step's
    own report judges `2 * s` over it: the first build and a later batch are
    both accepted."""
    _put(str(tmp_path / "t"), FAR)
    node = _steps(tmp_path, _sums, last)
    node.refresh(engine=engine)
    assert node._stage is not None
    linear = node._stage.view.linear
    assert linear is not None and linear.exact
    assert sorted(node._stage.view.rows()) == [(2,)]
    _put(str(tmp_path / "t"), NEAR)
    node.refresh(engine=engine)
    assert sorted(node._stage.view.rows()) == [(1,), (2,)]


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("plain", [(), (_scaled,)], ids=["transforms", "a plain function"])
@pytest.mark.parametrize(
    "steps",
    [
        (_halves, lambda s: s.filter(s.s > 0.05).select("g")),
        (_sums, _scaled, lambda s: s.filter(s.s > 0.05).select("g")),
        (
            _sums,
            lambda s: s.mutate(q=s.s / 49),
            lambda s: s.filter(s.q > 0.05).mutate(again=s.s / 49).select("g", "again"),
        ),
    ],
    ids=["sum(x / 49)", "s / 49 between", "s / 49 in both"],
)
def test_the_first_build_refuses_a_double_an_earlier_step_rounds(tmp_path, steps, plain, engine):
    """The state keeps the sum exactly, but not what an engine rounds before it
    or between two steps. The first build says so, as a later batch would."""
    _put(str(tmp_path / "t"), FAR)
    with pytest.raises(UnsupportedError, match="a double that an earlier step computes"):
        _steps(tmp_path, *steps, plain=plain).refresh(engine=engine)


def test_exact_sums_need_no_check(tmp_path):
    """A state per group finishes the sums exactly: the group is kept."""
    _put(str(tmp_path / "t"), FAR)
    node = _node(tmp_path, [_kept])
    node.refresh()
    _put(str(tmp_path / "t"), NEAR)
    node.refresh()
    assert _groups(tmp_path) == [1, 2]
    _node(tmp_path, [_kept]).refresh(audit=True)


def test_exact_sums_need_no_pandas(monkeypatch):
    """`sverify[polars,delta]` installs none. The store swallowed the import
    error and kept the engine's rounded sums."""
    monkeypatch.setitem(sys.modules, "pandas", None)
    t = ibis.table(ibis.Schema.from_pyarrow(SCHEMA), name="t")
    plan = _linear.plan("kept", _kept(t))
    assert isinstance(plan, _linear.Linear) and plan.exact


def test_an_error_while_planning_the_exact_state_is_no_refusal(tmp_path, monkeypatch):
    """Only the planner's own refusal takes another strategy."""

    def broken(*args):
        raise ImportError("no such package")

    monkeypatch.setattr(_linear, "plan", broken)
    _put(str(tmp_path / "t"), FAR)
    with pytest.raises(ImportError, match="no such package"):
        _node(tmp_path, [_kept]).refresh()


def test_the_strategy_says_why_the_sums_are_not_exact(tmp_path):
    _put(str(tmp_path / "t"), FAR)
    node = _node(tmp_path, [lambda t: t.group_by("g").aggregate(s=t.x.sum(), top=t.x.max())])
    node.refresh()
    assert node._stage is not None
    view = node._stage.view
    assert view.strategy == "touched groups"
    assert "of doubles beside a MIN or MAX" in (view.cause or "")


@pytest.mark.parametrize("query", [_kept, _limit])
def test_kept_rows_of_0_11_say_that_their_sums_may_be_rounded(query):
    """A node that resumes on final buckets keeps rows 0.11 stored unchecked,
    a plain `HAVING` too: without pandas its sums were rounded."""
    t = ibis.table(ibis.Schema.from_pyarrow(SCHEMA), name="t")
    plain = t.group_by("g").aggregate(top=t.x.max(), n=t.r.sum())
    in_sql = sv.sql("SELECT g, sum(x) AS s FROM t GROUP BY g", tables={"t": t})
    for expr, sums in ((query(t), True), (in_sql, True), (plain, False)):
        assert incremental._sums_doubles(expr) == sums
    report = RetentionReport("hourly", "hour", 1, 0, 3, None, unchecked_since="0.11.0")
    assert "rounded" not in str(report)
    report._rounded = True
    assert "may be rounded, and a filter on one was not checked" in str(report)


def test_an_audit_of_kept_rows_names_the_release_that_stored_them(tmp_path):
    """A row 0.11 rounded in an open bucket isn't blamed on sverify alone."""
    _put(str(tmp_path / "t"), FAR)
    node = _node(tmp_path, [_kept])
    node.refresh()
    assert node._stage is not None
    view = node._stage.view
    assert "stored, which this node keeps" not in view._unmatched("out")
    view.unchecked_since = "0.11.0"
    assert "rows sverify 0.11.0 stored, which this node keeps" in view._unmatched("out")


def test_a_max_of_a_non_null_column_says_why_it_is_recomputed(tmp_path):
    """Planning it raised a TypeError, which the store swallowed (#5225)."""
    _put(str(tmp_path / "t"), FAR)
    node = _node(tmp_path, [lambda t: t.group_by("g").aggregate(top=t.r.max())])
    node.refresh()
    assert node._stage is not None
    view = node._stage.view
    assert view.strategy == "touched groups"
    assert "top is a MAX of a column that is never NULL" in (view.cause or "")


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("last", ["", " LIMIT 5"])
def test_steps_in_sql_are_judged_by_the_whole_query(tmp_path, last, engine):
    """The expression holds a step in SQL as text, sums and filters unseen."""

    @sv.transform(requires=REQUIRES, ensures=[sv.unique("g")])
    def sums(t):
        return sv.sql("SELECT g, sum(x) AS s FROM t GROUP BY g", tables={"t": t})

    @sv.transform(requires=[sv.unique("g")])
    def kept(s):
        return sv.sql(f"SELECT g FROM s WHERE s > 0.5 ORDER BY g{last}", tables={"s": s})

    _put(str(tmp_path / "t"), FAR + NEAR)
    node = DeltaSource(str(tmp_path / "t"), name="t").pipe(sums).pipe(kept)
    with pytest.raises((PreconditionError, UnsupportedError), match="Nothing was stored"):
        node.refresh(engine=engine)


def test_an_integer_decides_beside_a_double(tmp_path):
    """The first step computes a rounded sum, and the second filters on the
    integer beside it."""
    _put(str(tmp_path / "t"), FAR + NEAR)
    node = (
        DeltaSource(str(tmp_path / "t"), name="t")
        .pipe(
            sv.transform(requires=REQUIRES, ensures=[sv.unique("g")])(
                lambda t: t.group_by("g").aggregate(s=t.x.sum(), n=t.r.nunique())
            )
        )
        .pipe(sv.transform()(lambda s: s.filter(s.n > 0).select("g")))
    )
    node.refresh()
    assert node._stage is not None
    assert sorted(node._stage.view.rows()) == [(1,), (2,), (3,)]


def test_a_stored_inner_sum_may_be_added_up_and_filtered(tmp_path):
    """Its table fixes the inner values, so the outer sum has its own check."""
    bounds = [_.s.between(-1e21, 1e21), sv.max_rows(1000)]

    @sv.transform(requires=REQUIRES, ensures=bounds)
    def inner(t):
        return t.group_by(["r", "g"]).aggregate(s=t.x.sum())

    @sv.transform(requires=bounds)
    def outer(i):
        sums = i.group_by("g").aggregate(s=i.s.sum())
        return sums.filter(sums.s > 0.5).select("g").order_by("g").limit(5)

    _put(str(tmp_path / "t"), FAR + NEAR)
    stored = inner(DeltaSource(str(tmp_path / "t"), name="t"))
    stored = stored.write(DeltaSink(str(tmp_path / "inner")))
    outer(stored).write(DeltaSink(str(tmp_path / "out"))).refresh()
    assert _groups(tmp_path) == [1, 2]


@pytest.mark.parametrize("proved", [True, False])
def test_a_rank_by_a_rounded_sum_is_not_stored(tmp_path, proved):
    """Under an engine's own semantics, and unproved, a node is exempt from
    the rule for several transforms, not from the sink's: a rerun may rank
    otherwise (ruling 521, P5)."""
    unproved: dict[str, Any] = {} if proved else {"ensures": [_.k > 5], "on_unproved": "warn"}

    @sv.transform(requires=REQUIRES, semantics="duckdb", **unproved)
    def ranks(t):
        sums = t.group_by("g").aggregate(s=t.x.sum())
        return sums.select("g", k=ibis.row_number().over(order_by=[sums.s, sums.g]))

    _put(str(tmp_path / "t"), FAR + NEAR)
    node = ranks(DeltaSource(str(tmp_path / "t"), name="t"))
    with pytest.raises(RouteError, match="a rerun must give the same result"):
        node.write(DeltaSink(str(tmp_path / "out"))).refresh()
    assert not (tmp_path / "out").exists()


@pytest.mark.filterwarnings("ignore::sverify.errors.SverifyWarning")
def test_an_unproved_node_is_checked_and_stored(tmp_path):
    """Its refresh makes the margin check, so a sink takes it (ruling 521, H5)."""
    unproved: dict[str, Any] = {"ensures": [_.g > 5], "on_unproved": "warn"}
    _put(str(tmp_path / "t"), FAR)
    node = _node(tmp_path, [_limit], **unproved)
    node.refresh()
    assert _groups(tmp_path) == [2]
    _put(str(tmp_path / "t"), NEAR)
    with pytest.raises(PreconditionError, match="within its bound of the threshold"):
        node.refresh()
    assert _groups(tmp_path) == [2]


def test_steps_without_a_double_are_not_refused(tmp_path):
    """A whole query asked for its assumed preconditions alone, here that an
    integer SUM fits, is no reason to refuse a filter on it."""
    _put(str(tmp_path / "t"), FAR)
    node = (
        DeltaSource(str(tmp_path / "t"), name="t")
        .pipe(sv.transform(requires=REQUIRES)(lambda t: t.group_by("g").aggregate(n=t.r.sum())))
        .pipe(sv.transform()(lambda s: s.filter(s.n > 0).select("g")))
    )
    node.refresh()
    assert node._stage is not None
    assert sorted(node._stage.view.rows()) == [(2,), (3,)]


def test_the_way_out_the_error_names(tmp_path):
    """The aggregate in a sink of its own, and the filter in the next node."""
    _put(str(tmp_path / "t"), FAR + NEAR)
    sums = DeltaSource(str(tmp_path / "t"), name="t").pipe(
        sv.transform(requires=REQUIRES, ensures=[sv.unique("g")])(
            lambda t: t.group_by("g").aggregate(s=t.x.sum())
        )
    )
    stored = sums.write(DeltaSink(str(tmp_path / "sums")))
    kept = stored.pipe(
        sv.transform()(lambda s: s.filter(s.s > 0.5).select("g").order_by("g").limit(5))
    )
    kept.write(DeltaSink(str(tmp_path / "out"))).refresh()
    assert _groups(tmp_path) == [1, 2]
