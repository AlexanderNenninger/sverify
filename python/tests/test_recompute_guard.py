"""Every path on which a node is computed again over what its sink stores, beside
a source that no longer returns some old rows (ruling 566). `nodes._may_replace`
decides them all: the rows stay unless the user changed the node."""

from __future__ import annotations

import os
import shutil
import warnings
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify import incremental
from sverify import nodes as stages
from sverify.errors import ConcurrentWriteError, SverifyWarning
from sverify.incremental import Cause, IncrementalView, Why
from sverify.io import (
    Batch,
    Contract,
    DeltaSink,
    DeltaSource,
    Sink,
    Source,
    StaticSource,
    from_frame,
    from_query,
)
from sverify.nodes import SinkKept

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

NAMES = pa.table({"x": pa.array([1, 2, 3], pa.int64()), "y": pa.array([7, 8, 9], pa.int64())})
ALL = [(1, 7), (2, 8), (3, 9)]


class Events(Source):
    """Rows with a growing key, of which old ones are purged."""

    lost = False  # the recorded cursor

    def __init__(self, ks: list[int]) -> None:
        super().__init__("events", assumes="k only grows")
        self.ks = ks

    def _table(self, ks: list[int]) -> pa.Table:
        return pa.table({"k": pa.array(ks, pa.int64())})

    def read(self, since: Any) -> Batch | None:
        new = [k for k in self.ks if since is None or k > since]
        return Batch(table=self._table(new), cursor=max(new, default=since))

    def restore(self, cursor: Any) -> Any:
        return None if self.lost else self._table([k for k in self.ks if k <= cursor])


class Unreadable(Sink):
    """A sink whose rows can't be read back."""

    def __init__(self, held: dict[str, Any]) -> None:
        super().__init__("out")
        self.held = held

    def contract(self, version: int | None = None) -> Contract | None:
        return self.held.get("record")

    def write(self, change: Any) -> None:
        self.held.update(record=change.contract, rows=change.table.to_pylist())


class Job:
    """`events` joined with `names`, started again in a new process each time."""

    def __init__(self, root: Path, engine: str) -> None:
        self.root, self.engine = root, engine
        self.ks, self.held = [1, 2, 3], {}
        self.names, self.out = str(root / "names"), str(root / "out")
        self.source: Callable[[], Any] = lambda: DeltaSource(self.names, name="names")
        self.sink: Callable[[], Sink] = lambda: DeltaSink(self.out)
        self.events: Callable[[], Source] = lambda: Events(self.ks)
        self.step: Any = lambda e, n: e.join(n, e.k == n.x).select("k", "y")
        self.kw: dict[str, Any] = {}
        self.create()

    def create(self) -> None:
        write_deltalake(self.names, NAMES)
        write_deltalake(self.names, NAMES.slice(0, 0), mode="append")

    def node(self) -> Any:
        joined = sv.transform(**self.kw)(lambda events, names: self.step(events, names))
        return joined(self.events(), self.source()).write(self.sink())

    def refresh(self) -> Any:
        return self.node().refresh(engine=self.engine)

    def rows(self) -> list[tuple[Any, ...]]:
        rows = self.held.get("rows")
        if rows is None:
            rows = DeltaTable(self.out).to_pyarrow_table().to_pylist()
        return sorted(tuple(r.values()) for r in rows)


def query_changed(job: Job, _: Any) -> None:
    job.step = lambda e, n: e.join(n, e.k == n.x).filter(e.k > 0).select("k", "y")


def semantics_changed(job: Job, _: Any) -> None:
    job.kw = {"semantics": "duckdb"}


def conditions_changed(job: Job, _: Any) -> None:
    job.kw = {"requires": {"events": [ibis._.k > -1]}, "on_violation": "quarantine"}


def static_changed(job: Job, _: Any) -> None:
    more = pa.table({"x": pa.array([1, 2, 3, 4], pa.int64()), "y": [7, 8, 9, 10]})
    job.source = lambda: StaticSource(more, version=2, name="names")


def frame_before(job: Job, _: Any) -> None:
    job.source = lambda: from_frame(lambda: NAMES, name="names")


def frame_changed(job: Job, _: Any) -> None:
    """Its rows come from a callable, and no version of them is kept. It is
    treated as a static table: today's warning."""
    more = pa.table({"x": pa.array([1, 2, 3, 4], pa.int64()), "y": [7, 8, 9, 10]})
    job.source = lambda: from_frame(lambda: more, name="names")


def other_sources(job: Job, _: Any) -> None:
    job.source = lambda: DeltaSource(job.names, name="labels")


def meaning_changed(job: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    changes = (*incremental.MEANING_CHANGES, "D999")
    monkeypatch.setattr(incremental, "MEANING_CHANGES", changes)
    monkeypatch.setitem(incremental.MEANING_TESTS, "D999", lambda plan: True)


def another_release(job: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    """The plan differs, and sverify may read the same query in another form."""
    query_changed(job, monkeypatch)
    runtime = incremental._plugins.runtime
    monkeypatch.setattr(
        incremental._plugins, "runtime", lambda e: {**runtime(e), "sverify": "99.0.0"}
    )


def engine_changed(job: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    why = Why("the engine changed and the plan leaves a value open", Cause.ENGINE)
    monkeypatch.setattr(IncrementalView, "_engine_change", lambda *_: (why, None))


def recreated(job: Job, _: Any) -> None:
    shutil.rmtree(job.names)
    job.create()


def behind(job: Job, _: Any) -> None:
    os.remove(f"{job.names}/_delta_log/{1:020}.json")


def cursor_lost(job: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Events, "lost", True)


def vacuumed(job: Job, _: Any) -> None:
    write_deltalake(job.names, NAMES, mode="overwrite")
    DeltaTable(job.names).vacuum(0, dry_run=False, enforce_retention_duration=False)


def no_stable_text(job: Job, _: Any) -> None:
    """The condition is the one it was, and sverify can't tell."""
    job.kw = {"requires": {"events": [lambda t: t.k > -1]}, "on_violation": "quarantine"}


def another_writer(job: Job, _: Any) -> None:
    row = pa.table({"k": pa.array([5], pa.int64()), "y": pa.array([5], pa.int64())})
    write_deltalake(job.out, row, mode="append")


def record_gone(job: Job, _: Any) -> None:
    """The same rows, written by somebody else."""
    rows = DeltaTable(job.out).to_pyarrow_table()
    shutil.rmtree(job.out)
    write_deltalake(job.out, rows)


class Reason(NamedTuple):
    what: Callable[[Job, Any], None]
    cause: Cause
    before: Callable[[Job, Any], None] | None = None
    """What the job was like at its first run."""


def static_before(job: Job, _: Any) -> None:
    job.source = lambda: StaticSource(NAMES, version=1, name="names")


PATHS = [
    Reason(query_changed, Cause.USER),
    Reason(semantics_changed, Cause.USER),
    Reason(conditions_changed, Cause.USER),
    Reason(static_changed, Cause.USER, static_before),
    Reason(frame_changed, Cause.USER, frame_before),
    Reason(other_sources, Cause.USER),
    Reason(meaning_changed, Cause.SVERIFY),
    Reason(another_release, Cause.SVERIFY),
    Reason(engine_changed, Cause.ENGINE),
    Reason(recreated, Cause.SOURCE),
    Reason(behind, Cause.SOURCE),
    Reason(cursor_lost, Cause.READ),
    Reason(vacuumed, Cause.READ),
    Reason(no_stable_text, Cause.READ, no_stable_text),
    Reason(another_writer, Cause.SINK),
    Reason(record_gone, Cause.SINK),
]
"""A reason to compute a node again belongs here, with the cause that decides
whether rows may go."""


def test_every_cause_has_a_path() -> None:
    assert {p.cause for p in PATHS} == set(Cause)


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[Why]:
    """The causes that `_may_replace` was asked about."""
    seen: list[Why] = []
    guard = stages._may_replace

    def ask(*args: Any) -> None:
        seen.append(args[-1])
        guard(*args)

    monkeypatch.setattr(stages, "_may_replace", ask)
    return seen


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.what.__name__)
def test_the_only_copy_stays(tmp_path, monkeypatch, asked, path: Reason, engine: str) -> None:
    job = Job(tmp_path, engine)
    if path.before is not None:
        path.before(job, monkeypatch)
    job.refresh()
    assert (job.rows(), asked) == (ALL, [])
    job.ks.remove(1)
    path.what(job, monkeypatch)
    before = job.rows()
    if path.cause is Cause.USER:
        with pytest.warns(SverifyWarning, match=r"1 of them not in the result .* are lost from it"):
            report = job.refresh()
        assert report.writes[0].mode == "overwrite" and job.rows() == ALL[1:]
    else:
        for _again in range(2):
            with pytest.raises(SinkKept, match="Nothing was written.* no longer returns rows"):
                job.refresh()
            assert job.rows() == before
    assert asked


@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.what.__name__)
def test_with_every_row_still_there_it_goes_on(tmp_path, monkeypatch, asked, path: Reason) -> None:
    """But for a row that another writer added, which nobody can compute."""
    job = Job(tmp_path, "duckdb")
    if path.before is not None:
        path.before(job, monkeypatch)
    job.refresh()
    path.what(job, monkeypatch)
    with warnings.catch_warnings():
        warnings.simplefilter("error", SverifyWarning)
        job.refresh()
    assert job.rows() == ALL and asked


@pytest.mark.parametrize(
    "path", [p for p in PATHS if p.cause is Cause.USER], ids=lambda p: p.what.__name__
)
def test_the_users_change_can_be_made_to_stop(tmp_path, monkeypatch, path: Reason) -> None:
    """The one switch that the maintainer's answer sets (ruling 566, R5)."""
    monkeypatch.setattr(stages, "USER_CHANGE_STOPS", True)
    job = Job(tmp_path, "duckdb")
    if path.before is not None:
        path.before(job, monkeypatch)
    job.refresh()
    job.ks.remove(1)
    path.what(job, monkeypatch)
    with pytest.raises(SinkKept):
        job.refresh()
    assert job.rows() == ALL


def test_a_sink_that_cannot_be_read_back_warns_at_each_restart(tmp_path, asked) -> None:
    job = Job(tmp_path, "duckdb")
    job.sink = lambda: Unreadable(job.held)
    with warnings.catch_warnings():
        warnings.simplefilter("error", SverifyWarning)
        job.refresh()
    job.ks.remove(1)
    for _again in range(2):
        with pytest.warns(SverifyWarning, match="can't be read back, so they weren't compared"):
            report = job.refresh()
        assert "weren't compared" in str(report.nodes[0].started)
    assert len(asked) == 2


@pytest.mark.parametrize("purge", [False, True])
def test_doubles_are_compared_up_to_what_a_rerun_reproduces(tmp_path, monkeypatch, purge) -> None:
    """Ruling 566, amendment A2: a group whose rows were purged keeps its key,
    so its sum has to be compared, but not in its last digits."""
    values = {k: 0.1 * k for k in range(1, 9)}
    order = list(values)

    def read(k: Any) -> pa.Table:
        ks = [x for x in order if k is None or x > k]
        v = pa.array([values[x] for x in ks], pa.float64())
        return pa.table({"k": pa.array(ks, pa.int64()), "v": v})

    bounded = {"events": [ibis._.v.between(-1000, 1000), ibis._.v.notnull(), sv.max_rows(1000)]}
    total = sv.transform(requires=bounded)(
        lambda events: events.group_by(g=events.k % 2).aggregate(s=events.v.sum())
    )

    def job() -> Any:
        source = from_query(read, cursor_on="k", name="events")
        return total(source).write(DeltaSink(str(tmp_path / "out")))

    job().refresh()
    order.reverse()
    engine_changed(None, monkeypatch)  # type: ignore[arg-type]
    if purge:
        order.remove(1)
        with pytest.raises(SinkKept, match=r"holds 1 row\(s\)"):
            job().refresh()
    else:
        job().refresh()


@pytest.mark.parametrize(
    "query",
    [
        lambda events: events.limit(3).select("k"),
        lambda events: events.group_by(g=events.k % 2).aggregate(s=events.k.first()),
    ],
)
def test_no_sink_holds_rows_that_the_engine_chose(tmp_path, query) -> None:
    """So a comparison never meets another choice (ruling 566, amendment A2)."""
    source = from_query(
        lambda k: pa.table({"k": pa.array([1, 2], pa.int64())}), cursor_on="k", name="events"
    )
    with pytest.raises(sv.errors.RouteError, match="a rerun must give the same result"):
        source.pipe(query).write(DeltaSink(str(tmp_path / "out"))).refresh()


def test_iceberg_without_its_record_is_kept(tmp_path) -> None:
    pytest.importorskip("pyiceberg")
    from pyiceberg.catalog.sql import SqlCatalog

    from sverify.io import IcebergSink

    catalog = SqlCatalog("c", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
    catalog.create_namespace("db")
    job = Job(tmp_path, "duckdb")
    job.sink = lambda: IcebergSink(catalog, "db.out")

    def rows() -> list[tuple[Any, ...]]:
        table = catalog.load_table("db.out").scan().to_arrow()
        return sorted(tuple(r.values()) for r in table.to_pylist())

    job.refresh()
    job.ks.remove(1)
    with catalog.load_table("db.out").transaction() as t:
        t.remove_properties("sverify.contract")
    with pytest.raises(SinkKept, match="the table has no record of sverify's"):
        job.refresh()
    assert rows() == ALL


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_job_behind_in_one_source_does_not_replace_the_other_ones_rows(tmp_path, engine) -> None:
    """#5867 (ruling 567, R6): neither job's state is at or after the other's,
    and the source has purged what the first one stored."""
    ks, out = [1, 2, 3, 4, 5], str(tmp_path / "out")
    paths = {t: str(tmp_path / t) for t in "ab"}

    def add(t: str, *xs: int) -> None:
        write_deltalake(paths[t], pa.table({"x": pa.array(xs, pa.int64())}), mode="append")

    def job() -> tuple[Any, Any, Callable[[], Any]]:
        a, b = (DeltaSource(paths[t], name=t) for t in "ab")

        @sv.transform()
        def known(events: Any, a: Any, b: Any) -> Any:
            both = a.union(b)
            return events.join(both, events.k == both.x).select("k")

        node = known(Events(ks), a, b).write(DeltaSink(out))
        return a, b, lambda: node.refresh(engine=engine)

    def rows() -> list[int]:
        return sorted(r["k"] for r in DeltaTable(out).to_pyarrow_table().to_pylist())

    add("a", 1)
    add("b", 2)
    a, _b, first = job()
    _a, b, second = job()
    first()
    second()
    add("a", 3)
    add("b", 4)
    add("b", 5)
    late = a.latest, b.latest
    a.latest = b.latest = lambda: 0  # each job read one table before its last commits
    first()
    assert rows() == [1, 2, 4, 5]
    ks[:] = [5]
    with pytest.raises(ConcurrentWriteError, match="events may no longer return the rows"):
        second()
    assert rows() == [1, 2, 4, 5]
    a.latest, b.latest = late
    second()  # it has read every row, and is behind in no table now
    assert rows() == [1, 2, 3, 4, 5]
    first()
    assert rows() == [1, 2, 3, 4, 5]


def test_final_buckets_of_a_table_without_its_record_are_kept(tmp_path) -> None:
    """#5759: the log no longer has sverify's commit, and a Delta source that
    deletes old rows forgets none by itself."""
    out, src = str(tmp_path / "out"), str(tmp_path / "events")
    day = pa.table(
        {"ts": pa.array([0, 10 * 3600 * 10**6], pa.timestamp("us")), "n": pa.array([1, 2])}
    )
    write_deltalake(src, day, configuration={"delta.enableChangeDataFeed": "true"})
    late = sv.arrives_within("ts", "PT1H")
    times = [ibis._.ts >= datetime(1970, 1, 1), ibis._.ts < datetime(2100, 1, 1)]

    def refresh() -> Any:
        @sv.transform(requires={"events": [late, *times]})
        def hourly(events: Any) -> Any:
            return events.group_by(hour=events.ts.truncate("h")).aggregate(rows=events.count())

        return hourly(DeltaSource(src, name="events")).write(DeltaSink(out)).refresh()

    refresh()
    DeltaTable(src).delete("n = 1")
    refresh()
    rows = DeltaTable(out).to_pyarrow_table()
    assert rows.num_rows == 2
    shutil.rmtree(out)
    write_deltalake(out, rows)
    with pytest.raises(SinkKept, match="no record of sverify's.*final time buckets"):
        refresh()
    assert DeltaTable(out).to_pyarrow_table().num_rows == 2


FIX = Why("sverify changed what the node computes", Cause.SVERIFY)


def _only_copy(node: Any) -> list[str]:
    """As the upgrade pass asks (ruling 563, F2): of a view that resumed, with no error."""
    stage = node._stage
    return stages._only_copy(stage.view, node.sink, node.sink._stored(), FIX, node._leaves())


def test_the_reasons_for_an_only_copy_of_a_resumed_node(tmp_path) -> None:
    def hourly(late: bool) -> Any:
        times = [ibis._.ts >= datetime(1970, 1, 1), ibis._.ts < datetime(2100, 1, 1)]
        within = [sv.arrives_within("ts", "PT1H")] if late else []
        source, sink = tmp_path / f"events{late}", tmp_path / f"hourly{late}"
        if not source.exists():
            day = pa.table(
                {"ts": pa.array([0, 10 * 3600 * 10**6], pa.timestamp("us")), "n": [1, 2]}
            )
            write_deltalake(str(source), day, configuration={"delta.enableChangeDataFeed": "true"})

        @sv.transform(requires={"events": [*within, *times]})
        def counted(events: Any) -> Any:
            return events.group_by(hour=events.ts.truncate("h")).aggregate(rows=events.count())

        return counted(DeltaSource(str(source), name="events")).write(DeltaSink(str(sink)))

    for late in (False, True):
        hourly(late).refresh()
        complete = hourly(late)
        complete.refresh()
        assert _only_copy(complete) == []
        DeltaTable(str(tmp_path / f"events{late}")).delete("n = 1")
        complete.refresh()
        after = hourly(late)
        after.refresh()
        reasons = _only_copy(after)
        assert len(reasons) == late
        assert all("holds final buckets of hour" in r and "expired 1" in r for r in reasons)

    job = Job(tmp_path, "duckdb")
    job.refresh()
    again = job.node()
    again.refresh()
    assert ["events no longer returns" in r for r in _only_copy(again)] == [True]
