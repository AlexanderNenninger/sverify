"""After a refresh that stopped, the sink's last commit says which buckets are final, for
the running job as for a restarted one (#6626, ruling 664): a deleted row stays deleted."""

from __future__ import annotations

import warnings
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from typing import Any

import pytest

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import PreconditionError
from sverify.incremental import IncrementalView, Pipeline
from sverify.io import DeltaSink, DeltaSource, IcebergSink, Sink
from sverify.nodes import SinkKept

pytest.importorskip("deltalake")
from deltalake import DeltaTable  # noqa: E402

from test_final_buckets_two_jobs import T0, IcebergLake, Lake  # noqa: E402

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

STOPS = ["before", "after"]
"""Where the write stops: before its commit, or after it landed."""


@pytest.fixture(autouse=True)
def judged(monkeypatch) -> Iterator[list[Any]]:
    """Each batch is judged by the final buckets that the sink's record names, neither more
    nor fewer: a delete is an expiry there, and there alone the write keeps the rows."""
    arrivals, seen = Pipeline._arrivals, []

    def checked(self: Pipeline, *args: Any) -> Any:
        for v in self._views:
            spec = v.retention
            if spec is None or not v._sinks or not v._retires():
                continue
            cutoff = spec.cutoff(v._final_latest())
            named = [None if (c := s.contract()) is None else c.retention for s in v._sinks]
            last = [None if r is None else r["final_through"] for r in named]
            if len(last) == 1 and last[0] is not None:
                seen.append(last[0])
                assert cutoff is not None and spec.start(cutoff).isoformat() == last[0]
        return arrivals(self, *args)

    monkeypatch.setattr(Pipeline, "_arrivals", checked)
    yield seen


@sv.transform(requires={"samples": [sv.arrives_within("ts", timedelta(hours=1))]})
def hourly(samples: Any) -> Any:
    return samples.group_by(hour=samples.ts.truncate("h")).aggregate(n=samples.count())


def stopped(job: Callable[[], Any], stop: str, sink: type[Sink] = DeltaSink) -> None:
    """A refresh whose write loses its connection."""
    write = sink.write

    def stops(self: Any, change: Any) -> Any:
        if stop == "after":
            write(self, change)
        raise OSError("the connection is gone")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sink, "write", stops)
        with pytest.raises(OSError, match="connection is gone"):
            job()


def gone(lake: Lake, hour: int, *, source: bool = True, sink: bool = True) -> None:
    """Delete an hour's rows for good."""
    start, end = T0 + timedelta(hours=hour), T0 + timedelta(hours=hour + 1)
    if source:
        DeltaTable(lake.samples).delete(f"ts >= '{start}' and ts < '{end}'")
    if sink:
        DeltaTable(lake.out).delete(f"hour = '{start}'")


def deletes_told(job: Callable[[], Any]) -> int:
    """Refresh, and count the warnings of rows deleted from final buckets."""
    with warnings.catch_warnings(record=True) as said:
        warnings.simplefilter("always")
        job()
    return sum("another writer deleted 1 row(s) from final" in str(w.message) for w in said)


def goes_on(lake: Lake, job: Callable[[], Any], rows: dict[int, int]) -> None:
    """Nothing comes back later, in this job or the next, which resumes."""
    assert lake.rows() == rows
    job()
    lake.arrive(14)
    job()
    assert "resumed from" in str(lake.job()())
    assert lake.rows() == rows | {14: 1}


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("stop", STOPS)
@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("hour", [1, 10])
def test_a_deleted_row_stays_deleted(tmp_path, engine, stop, restart, hour, judged) -> None:
    """Hour 1 is final before the stop, hour 10 by the row at 13 that the stopped refresh
    reads. It warns where the last commit named the bucket final."""
    lake = Lake(tmp_path, engine)
    job = lake.job()
    job()
    if restart:
        job = lake.job()
    lake.arrive(13)
    stopped(job, stop)
    gone(lake, hour)
    final = hour == 1 or stop == "after"
    assert deletes_told(job) == final
    goes_on(lake, job, {h: n for h, n in {1: 1, 10: 2, 13: 1}.items() if h != hour})
    assert judged


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_row_deleted_before_it_was_written_is_never_written(tmp_path, engine) -> None:
    lake = Lake(tmp_path, engine)
    job = lake.job()
    job()
    lake.arrive(11)
    lake.arrive(13)
    stopped(job, "before")
    gone(lake, 11, sink=False)
    assert deletes_told(job) == 0
    goes_on(lake, job, {1: 1, 10: 2, 13: 1})


def test_a_late_row_that_the_stopped_refresh_read_goes_with_its_bucket(tmp_path) -> None:
    lake = Lake(tmp_path)
    job = lake.job()
    job()
    lake.arrive(10.75)
    lake.arrive(13)
    stopped(job, "before")
    gone(lake, 10)
    job()
    goes_on(lake, job, {1: 1, 13: 1})


@pytest.mark.parametrize("stop", STOPS)
def test_a_delete_in_the_source_alone_follows_the_last_commit(tmp_path, stop) -> None:
    """A bucket that no commit named final is open, and follows the source. In a final one
    the delete is the source's expiry: the row stays, and the record counts it."""
    lake = Lake(tmp_path)
    job = lake.job()
    job()
    lake.arrive(13)
    stopped(job, stop)
    gone(lake, 10, sink=False)
    job()
    final = stop == "after"
    record = lake.sink().contract().retention
    assert record["expired"] == (2 if final else 0)
    goes_on(lake, job, {1: 1, 13: 1} | ({10: 2} if final else {}))


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
@pytest.mark.parametrize("where", ["source", "sink", "both"])
@pytest.mark.parametrize("restart", [False, True])
def test_a_stop_between_the_commit_and_the_drop(tmp_path, engine, error, where, restart) -> None:
    """The commit names hour 10 final, and the job stops before it drops the bucket: the
    source's expiry keeps the row, and one deleted from the sink stays deleted."""
    lake = Lake(tmp_path, engine)
    job = lake.job()
    job()
    if restart:
        job = lake.job()
    lake.arrive(13)

    def stops(self: Pipeline) -> None:
        raise error("stopped")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Pipeline, "release", stops)
        with pytest.raises(error, match="stopped"):
            job()
    gone(lake, 10, source=where != "sink", sink=where != "source")
    assert deletes_told(job) == (where != "source")
    goes_on(lake, job, {1: 1, 13: 1} | ({10: 2} if where == "source" else {}))


def test_a_row_deleted_in_the_sink_alone_comes_back_in_an_open_bucket(tmp_path) -> None:
    lake = Lake(tmp_path)
    job = lake.job()
    job()
    lake.arrive(13)
    stopped(job, "before")
    gone(lake, 10, source=False)
    job()
    goes_on(lake, job, {1: 1, 10: 2, 13: 1})


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("stop", STOPS)
@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("change", ["update", "add"])
def test_another_writers_change_of_a_final_bucket_stops(
    tmp_path, engine, stop, restart, change
) -> None:
    lake = Lake(tmp_path, engine)
    job = lake.job()
    job()
    if restart:
        job = lake.job()
    lake.arrive(13)
    stopped(job, stop)
    if change == "update":
        lake.meddle()
    else:
        lake.add_foreign()
    left = lake.rows()
    for _again in range(2):
        with pytest.raises(SinkKept, match="another writer changed final buckets of hour"):
            job()
    assert lake.rows() == left


def test_a_late_row_is_refused_by_what_the_stopped_refresh_read(tmp_path) -> None:
    """The watermark is the source's promise, whatever the sink holds."""
    lake = Lake(tmp_path)
    job = lake.job()
    job()
    lake.arrive(13)
    stopped(job, "before")
    lake.arrive(10.25)
    with pytest.raises(PreconditionError, match=r"1 inserted row.* before the watermark"):
        job()
    assert lake.rows() == {1: 1, 10: 2}


@pytest.mark.parametrize("stop", STOPS)
def test_an_early_delete_in_an_open_bucket_is_refused_by_the_last_commit(tmp_path, stop) -> None:
    """13:40 makes 12:40 the watermark, so the row at 12:20 is in an open bucket."""
    lake = Lake(tmp_path)
    job = lake.job()
    job()
    lake.arrive(12 + 1 / 3)
    lake.arrive(13 + 2 / 3)
    stopped(job, stop)
    gone(lake, 12, sink=False)
    if stop == "before":  # the last commit's watermark is 9:30
        job()
        assert lake.rows() == {1: 1, 10: 2, 13: 1}
        return
    with pytest.raises(PreconditionError, match=r"1 deleted row.*12:40:00, in a time bucket"):
        job()


@pytest.mark.parametrize("hour", [1, 10])
def test_another_jobs_commit_after_the_stop_decides(tmp_path, hour) -> None:
    lake = Lake(tmp_path)
    job, other = lake.job(), lake.job()
    job()
    lake.arrive(13)
    stopped(job, "before")
    other()
    gone(lake, hour)
    left = {h: n for h, n in {1: 1, 10: 2, 13: 1}.items() if h != hour}
    with pytest.raises(SinkKept, match="another writer changed its rows"):
        lake.job()()  # as documented: a job that starts here can't tell what changed
    job()
    assert lake.rows() == left


def test_a_sink_that_cant_be_read_before_the_sources_stops_with_nothing_applied(
    tmp_path, monkeypatch
) -> None:
    lake = Lake(tmp_path)
    job = lake.job()
    job()
    lake.arrive(13)
    stopped(job, "after")
    gone(lake, 10)

    def lost(self: Any, version: Any = None) -> Any:
        raise OSError("still no connection")

    with monkeypatch.context() as patch, pytest.raises(OSError, match="still no"):
        patch.setattr(DeltaSink, "contract", lost)
        job()
    assert deletes_told(job) == 1
    goes_on(lake, job, {1: 1, 13: 1})


class Rows(Sink):
    """A sink in memory that keeps retired buckets."""

    keeps_retired = True

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.rows: dict[datetime, int] = {}
        self.fails = False

    def write(self, change: Any) -> None:
        if self.fails:
            raise OSError("the connection is gone")
        if change.replace:
            self.rows.clear()
        for r in change.deletes.to_pylist():
            del self.rows[r["hour"]]
        self.rows |= {r["hour"]: r["n"] for r in change.inserts.to_pylist()}


def test_a_bucket_is_final_once_every_sink_has_it(tmp_path) -> None:
    """One of two sinks committed before the stop: a delete still leaves both."""
    lake = Lake(tmp_path)
    pipe = Pipeline(sv.connect())
    view = pipe.view("hourly", hourly(pipe.source("samples", DeltaSource(lake.samples))))
    sinks = [Rows("one"), Rows("two")]
    for s in sinks:
        s._attach(view)

    def refresh() -> list[dict[int, int]]:
        pipe.refresh(retire=False)
        for s in sinks:
            s._commit()
        pipe.retire()
        return [{at.hour: n for at, n in s.rows.items()} for s in sinks]

    assert refresh() == [{1: 1, 10: 2}] * 2
    lake.arrive(13)
    sinks[1].fails = True
    with pytest.raises(OSError, match="connection is gone"):
        refresh()
    sinks[1].fails = False
    gone(lake, 10, sink=False)
    assert refresh() == [{1: 1, 13: 1}] * 2
    assert view.expired_rows == 0
    gone(lake, 1, sink=False)  # final in both since the first refresh
    assert refresh() == [{1: 1, 13: 1}] * 2
    assert view.expired_rows == 1


@pytest.mark.parametrize("stop", STOPS)
def test_a_sink_that_keeps_no_final_bucket_follows_the_source(tmp_path, stop) -> None:
    """An `IcebergSink` may rewrite its whole table, so its node keeps every bucket."""
    lake = IcebergLake(tmp_path)
    job = lake.job()
    job()
    lake.arrive(13)
    stopped(job, stop, IcebergSink)
    gone(lake, 1, sink=False)
    job()
    assert lake.rows() == {10: 2, 13: 1}


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("full", ["stop before", "stop after", "another writer"])
def test_an_iceberg_sinks_node_keeps_each_bucket_after_a_full_write(
    tmp_path, engine, full, restart
) -> None:
    """A full write drops the final buckets from the state first, and this node has none."""
    lake = IcebergLake(tmp_path, engine)
    job = lake.job()
    job()
    lake.arrive(13)
    if full == "another writer":
        job()
        lake.add_foreign()
    else:
        stopped(job, full.split()[1], IcebergSink)
    if restart:
        job = lake.job()
    lake.arrive(14)
    job()
    assert lake.rows() == {1: 1, 10: 2, 13: 1, 14: 1}
    start = T0 + timedelta(hours=10)
    first = min(
        r for r in DeltaTable(lake.samples).to_pyarrow_table()["ts"].to_pylist() if r >= start
    )
    DeltaTable(lake.samples).delete(f"ts = '{first}'")
    for again in (job, lake.job()):
        again()
        assert lake.rows() == {1: 1, 10: 1, 13: 1, 14: 1}
    gone(lake, 1, sink=False)
    job()
    assert lake.rows() == {10: 1, 13: 1, 14: 1}


def test_a_node_computed_again_replaces_the_final_buckets_too(tmp_path, monkeypatch) -> None:
    """The record names them final, but the rows of another engine version may differ."""
    lake = Lake(tmp_path)
    lake.job()()
    lake.arrive(13)
    lake.job()()
    monkeypatch.setattr(IncrementalView, "_engine_change", lambda *_: ("the engine changed", None))
    lake.arrive(14)
    replaced, write = [], DeltaSink.write

    def seen(self: Any, change: Any) -> Any:
        replaced.append(sorted(r["hour"].hour for r in change.inserts.to_pylist()))
        return write(self, change)

    monkeypatch.setattr(DeltaSink, "write", seen)
    lake.job()()
    assert replaced == [[1, 10, 13, 14]]
    assert lake.rows() == {1: 1, 10: 2, 13: 1, 14: 1}
