"""Every path on which a node is computed again over what its sink stores, beside
a source that no longer returns some old rows (rulings 566 and 573).
`nodes._may_replace` decides them all by one rule: a stored row that the result
lacks stops the refresh, whoever caused the recompute. For a sink that can't be
read back the record decides, at the write (`_retention.refuse_unread_final`)."""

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
from sverify.incremental import IncrementalView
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
from sverify.io import _sink as writes
from sverify.nodes import SinkKept

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

import test_unreadable_sink as unread  # noqa: E402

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
        self.events: Callable[[], Any] = lambda: Events(self.ks)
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
    """Its rows come from a callable, and no version of them is kept."""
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
    why = "the engine changed and the plan leaves a value open"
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
    before: Callable[[Job, Any], None] | None = None
    """What the job was like at its first run."""


def static_before(job: Job, _: Any) -> None:
    job.source = lambda: StaticSource(NAMES, version=1, name="names")


PATHS = [
    Reason(query_changed),
    Reason(semantics_changed),
    Reason(conditions_changed),
    Reason(static_changed, static_before),
    Reason(frame_changed, frame_before),
    Reason(other_sources),
    Reason(meaning_changed),
    Reason(another_release),
    Reason(engine_changed),
    Reason(recreated),
    Reason(behind),
    Reason(cursor_lost),
    Reason(vacuumed),
    Reason(no_stable_text, no_stable_text),
    Reason(another_writer),
    Reason(record_gone),
]
"""A reason to compute a node again belongs here."""


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The reasons that `_may_replace` was asked about."""
    seen: list[str] = []
    guard = stages._may_replace

    def ask(*args: Any, **kw: Any) -> None:
        seen.append(args[-1])
        guard(*args, **kw)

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


def other_measure(job: Job, _: Any) -> None:
    job.step = lambda e, n: e.join(n, e.k == n.x).select("k", y=n.y.clip(lower=100))


def new_column(job: Job, _: Any) -> None:
    job.step = lambda e, n: e.join(n, e.k == n.x).select("k", "y", "x")


@pytest.mark.parametrize("change", [other_measure, new_column])
@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_changed_query_that_changes_every_row(tmp_path, change, engine: str) -> None:
    """sverify can't tell whether the change or the source has the rows gone
    (ruling 573, Q4). Beside a source that vouches for its rows it goes on."""
    job = Job(tmp_path, engine)
    job.refresh()
    change(job, None)
    with pytest.raises(SinkKept, match=r"Write the node to a new sink.* move the old table away"):
        job.refresh()
    assert job.rows() == ALL
    vouches = str(tmp_path / "events")
    write_deltalake(vouches, pa.table({"k": pa.array([1, 2, 3], pa.int64())}))
    job.events = lambda: DeltaSource(vouches, name="events")
    job.out += "2"
    query_changed(job, None)
    job.refresh()
    change(job, None)
    with warnings.catch_warnings():
        warnings.simplefilter("error", SverifyWarning)
        report = job.refresh()
    assert report.writes[0].mode == "overwrite"
    assert [row[1] for row in job.rows()] == ([100] * 3 if change is other_measure else [7, 8, 9])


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


def another_jobs_commit(job: unread.Job, _: Any) -> None:
    other = job.start()[0]
    other.refresh()
    job.put(5)
    assert other.refresh().writes[0].mode == "update"
    job.put(6)


def source_created_again(job: unread.Job, _: Any) -> None:
    shutil.rmtree(job.source)
    for hour in (5, 5, 6):
        job.put(hour)


def write_failed(job: unread.Job, node: Any) -> None:
    """The sink refused the write before, so the next one replaces every row."""
    job.put(6)
    with pytest.MonkeyPatch.context() as patch:

        def busy(*_: Any) -> None:
            raise ConcurrentWriteError("busy")

        patch.setattr(unread.Own, "write", busy)
        with pytest.raises((ValueError, ConcurrentWriteError)):  # it tries again by itself
            node.refresh()


@pytest.fixture
def asked_at_write(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The sinks that `refuse_unread_final` was asked about."""
    seen: list[str] = []
    guard = writes.refuse_unread_final

    def ask(view: IncrementalView, sink: Sink, record: Contract) -> None:
        seen.append(sink.location)
        guard(view, sink, record)

    monkeypatch.setattr(writes, "refuse_unread_final", ask)
    return seen


def test_a_restart_keeps_final_buckets_that_cannot_be_read_back(tmp_path, asked_at_write) -> None:
    job = unread._expired_job(tmp_path)
    before = job.stored()
    asked_at_write.clear()
    job.put(6)
    for again in range(2):
        with pytest.raises(SinkKept, match="counts 1 of their rows.* written to this sink"):
            job.start()[0].refresh()
        assert (job.stored(), len(asked_at_write)) == (before, again + 1)


@pytest.mark.parametrize("interrupted", [True, False])
@pytest.mark.parametrize("cause", [another_jobs_commit, source_created_again, write_failed])
def test_a_running_job_keeps_final_buckets_that_cannot_be_read_back(
    tmp_path, asked_at_write, cause, interrupted: bool
) -> None:
    """It has to replace every row of the sink, whose record counts an expired
    row (ruling 573, amendment E). A job that dropped its final buckets stops
    before. One interrupted between its commit and that has them no less gone."""
    job = unread._expired_job(tmp_path)
    node, _reads, _sink = job.start()
    with pytest.MonkeyPatch.context() as patch:
        if interrupted:

            def stop(_: Any) -> None:
                raise KeyboardInterrupt

            patch.setattr(incremental.Pipeline, "retire", stop)
            with pytest.raises(KeyboardInterrupt):
                node.refresh()
        else:
            node.refresh()
    cause(job, node)
    before = job.stored()
    asked_at_write.clear()
    for _again in range(2):
        with pytest.raises(SinkKept if interrupted else (ValueError, ConcurrentWriteError)):
            node.refresh()
        assert job.stored() == before and (0, 1) in before
    # Over buckets of another table the write stops first, by that record (ruling 649).
    assert bool(asked_at_write) == (interrupted and cause is not source_created_again)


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
    with pytest.raises(ConcurrentWriteError, match="the sink holds a later state of b"):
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


EPOCH = datetime(1970, 1, 1)


def _at(*hours: int) -> pa.Table:
    ts = pa.array([h * 3600 * 10**6 for h in hours], pa.timestamp("us"))
    return pa.table({"ts": ts, "n": pa.array(hours, pa.int64())})


def _hourly(source: Any, out: str, measure: str = "count") -> Any:
    times = [ibis._.ts >= EPOCH, ibis._.ts < datetime(2100, 1, 1)]

    @sv.transform(requires={"events": [sv.arrives_within("ts", "PT1H"), *times]})
    def hourly(events: Any) -> Any:
        by_hour = events.group_by(hour=events.ts.truncate("h"))
        return by_hour.aggregate(rows=getattr(events.n, measure)())

    return hourly(source).write(DeltaSink(out))


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("change", ["measure", "meaning"])
@pytest.mark.parametrize("expired", [False, True])
def test_a_recompute_over_final_buckets(
    tmp_path, monkeypatch, expired: bool, change: str, engine: str
) -> None:
    """The record's count of expired rows decides (ruling 573, amendment C):
    at zero the source still has every row, and the node is computed again."""
    src, out = str(tmp_path / "events"), str(tmp_path / "out")
    write_deltalake(src, _at(1, 5, 9), configuration={"delta.enableChangeDataFeed": "true"})

    def refresh(to: str = out, **kw: Any) -> Any:
        return _hourly(DeltaSource(src, name="events"), to, **kw).refresh(engine=engine)

    def rows(at: str = out) -> list[tuple[Any, ...]]:
        found = DeltaTable(at).to_pyarrow_table().to_pylist()
        return sorted(tuple(r.values()) for r in found)

    refresh()
    if expired:
        DeltaTable(src).delete("n = 1")
        refresh()
    record, before = DeltaSink(out).contract(), rows()
    assert record is not None and record.retention is not None and len(before) == 3
    assert record.retention["final_through"] and record.retention["expired"] == int(expired)
    kw = {"measure": "sum"} if change == "measure" else {}
    if change == "meaning":
        meaning_changed(None, monkeypatch)  # type: ignore[arg-type]
    if expired:
        for _again in range(2):
            with pytest.raises(SinkKept, match="expired 1 of their rows.*to a new sink"):
                refresh(**kw)
            assert rows() == before
        return
    assert refresh(**kw).nodes[0].started.startswith("computed: ")
    refresh(str(tmp_path / "fresh"), **kw)
    assert rows() == rows(str(tmp_path / "fresh"))
    assert [n for _hour, n in rows()] == ([1, 5, 9] if change == "measure" else [1, 1, 1])


def _union(events: Any, names: Any) -> Any:
    return events.mutate(y=events.k).union(names.select(k="x", y="y"))


BESIDE_A_VACUUM = {
    "union": _union,
    "grouped": lambda e, n: _union(e, n).group_by(p=ibis._.k % 2).agg(n=ibis._.count()),
    "left": lambda e, n: e.left_join(n, e.k == n.x).select("k", "y"),
    "inner": lambda e, n: e.join(n, e.k == n.x).select("k", "y"),
}


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("audit", [False, True])
@pytest.mark.parametrize("running", [False, True])
@pytest.mark.parametrize("query", BESIDE_A_VACUUM)
def test_a_recompute_inside_the_refresh_keeps_the_only_copy(
    tmp_path, query: str, running: bool, audit: bool, engine: str
) -> None:
    """The job resumes, and the refresh then finds the other table's old files gone and
    computes the node again. A union has nothing to compare before that (#6197)."""
    job = Job(tmp_path, engine)
    job.step = BESIDE_A_VACUUM[query]
    write_deltalake(job.names, pa.table({"x": [104], "y": [1]}), mode="append")
    job.refresh()
    held = job.rows()
    job.ks[:] = [3]
    node = job.node()
    if running:  # it has resumed before the vacuum, and its next refresh finds the files gone
        node.refresh(engine=engine)
    DeltaTable(job.names).update({"y": "y + 1"}, predicate="x = 104")
    DeltaTable(job.names).vacuum(0, dry_run=False, enforce_retention_duration=False)
    for _again in range(2):
        for _retry in range(2):  # an audit that couldn't compare the rows doesn't count as one
            with pytest.raises(SinkKept, match="changes of names since version 2 can't be read"):
                node.refresh(engine=engine, audit=audit)
            assert job.rows() == held
        node = job.node()


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("running", [False, True])
@pytest.mark.parametrize("query", BESIDE_A_VACUUM)
def test_an_audit_goes_on_after_a_vacuum_while_every_row_is_there(
    tmp_path, query: str, running: bool, engine: str
) -> None:
    """The control of the test above: `events` may forget rows and hasn't, and `names`
    lost none. The node is computed again, and later audits compare it (#6149)."""
    job = Job(tmp_path, engine)
    job.step = BESIDE_A_VACUUM[query]
    job.refresh()
    node = job.node()
    if running:
        node.refresh(engine=engine)
    if query != "grouped":  # there it would change a stored row
        write_deltalake(job.names, pa.table({"x": [105], "y": [1]}), mode="append")
    DeltaTable(job.names).optimize.compact()
    DeltaTable(job.names).vacuum(0, dry_run=False, enforce_retention_duration=False)
    before = job.rows()
    node.refresh(engine=engine, audit=True)
    assert job.rows() == before + ([(105, 1)] if query == "union" else [])
    write_deltalake(job.names, pa.table({"x": [107], "y": [1]}), mode="append")
    node.refresh(engine=engine, audit=True)
    job.node().refresh(engine=engine, audit=True)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("forgot", [False, True])
def test_a_table_read_as_a_whole_beside_a_source_that_forgets(
    tmp_path, monkeypatch, forgot: bool, engine: str
) -> None:
    """Its changed files can't be read apart, so a union is computed again too. The recorded
    version is there to compare with, so the changed row stops nothing while every other one
    is there."""
    job = Job(tmp_path, engine)
    job.step = _union
    job.refresh()
    held = job.rows()
    if forgot:
        job.ks[:] = [3]
    monkeypatch.setattr("sverify.io.delta._read_files", lambda *_args: None)
    DeltaTable(job.names).update({"y": "y + 1"}, predicate="x = 3")
    if forgot:
        with pytest.raises(SinkKept):
            job.refresh()
        assert job.rows() == held
    else:
        job.refresh()
        assert job.rows() == sorted({*held, (3, 10)} - {(3, 9)})


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("kind", ["delta", "iceberg"])
@pytest.mark.parametrize("query", BESIDE_A_VACUUM)
def test_tables_with_a_history_go_on_after_a_vacuum(
    tmp_path, query: str, kind: str, engine: str
) -> None:
    """The control: neither table forgets rows, so the node is computed again and the
    updated row replaces the old one, with nothing to stop for."""
    events = pa.table({"k": pa.array([1, 2, 3], pa.int64())})
    new = pa.table({"x": NAMES["x"], "y": pa.array([7, 8, 10], pa.int64())})
    job = Job(tmp_path, engine)
    job.step = BESIDE_A_VACUUM[query]
    if kind == "delta":
        at = str(tmp_path / "events")
        write_deltalake(at, events)
        job.events = lambda: DeltaSource(at, name="events")

        def vacuum() -> None:
            DeltaTable(job.names).update({"y": "10"}, predicate="x = 3")
            DeltaTable(job.names).vacuum(0, dry_run=False, enforce_retention_duration=False)
    else:
        pytest.importorskip("pyiceberg")
        from pyiceberg.catalog.sql import SqlCatalog

        from sverify.io import IcebergSource

        catalog = SqlCatalog("c", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
        catalog.create_namespace("db")
        for name, rows in (("events", events), ("names", NAMES)):
            catalog.create_table(f"db.{name}", rows.schema).append(rows)
        job.events = lambda: IcebergSource(catalog, "db.events", name="events")
        job.source = lambda: IcebergSource(catalog, "db.names", name="names")

        def vacuum() -> None:
            table = catalog.load_table("db.names")
            first = table.current_snapshot()
            assert first is not None
            old = [f.file.file_path for f in table.scan().plan_files()]
            table.overwrite(new)
            table.maintenance.expire_snapshots().by_id(first.snapshot_id).commit()
            for path in old:
                os.remove(path.removeprefix("file://"))

    job.refresh()
    held = job.rows()
    vacuum()
    job.refresh()
    fresh = Job(tmp_path / "fresh", engine)
    fresh.step, fresh.ks = job.step, job.ks
    write_deltalake(fresh.names, new, mode="overwrite")
    fresh.refresh()
    assert job.rows() == fresh.rows()
    assert query == "grouped" or job.rows() != held
