"""A refresh runs the margin check of a filter on a double sum before it stores
rows the engine computed (#5207), as `Report.run` does (`test_margin.py`).

The values of group 1 add up to 0.75 exactly. Added in the order below, an
engine gives 0.0 or -0.25 and drops the group from `HAVING SUM(x) > 0.5`.
"""

from __future__ import annotations

import sys

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify import _linear
from sverify._retention import RetentionReport
from sverify.errors import PreconditionError

pytest.importorskip("deltalake")

from deltalake import DeltaTable, write_deltalake

from sverify.io import DeltaSink, DeltaSource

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


def _count(kept: ibis.Table) -> ibis.Table:
    return kept.group_by("g").aggregate(n=kept.count()).order_by("g").limit(5)


SHAPES = {"limit": [_limit], "rank": [_rank], "distinct": [_distinct], "fused": [_by_row, _count]}
"""Each by its strategy: recompute and diff (twice), touched groups, and a
filter in a transform fused under the node's own."""


def _put(path, rows):
    table = pa.table({n: [r[i] for r in rows] for i, n in enumerate(SCHEMA.names)}, schema=SCHEMA)
    feed = {"delta.enableChangeDataFeed": "true"}
    write_deltalake(path, table, mode="append", configuration=feed)


def _node(tmp_path, steps, **options):
    first, *rest = steps
    node = DeltaSource(str(tmp_path / "t"), name="t").pipe(
        sv.transform(requires=REQUIRES, **options)(first)
    )
    for step in rest:
        node = node.pipe(sv.transform()(step))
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


def test_kept_rows_of_0_11_say_that_the_check_was_missing():
    """A node that resumes on final buckets keeps rows 0.11 stored unchecked."""
    report = RetentionReport("hourly", "hour", 1, 0, 3, None, unchecked_since="0.11.0")
    assert "threshold" not in str(report)
    report._margin = True
    assert "stored without the check that each sum is away" in str(report)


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
