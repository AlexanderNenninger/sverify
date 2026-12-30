"""A sink of one's own that keeps retired rows and can't be read back: it may
hold the only copy of its final buckets, and this process hands its rows to the
nodes that read the stored one (#5865, #5873)."""

from __future__ import annotations

import shutil
import warnings
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify as sv
from sverify.errors import ConcurrentWriteError, SverifyWarning
from sverify.io import DeltaSink, DeltaSource, Sink
from sverify.nodes import SinkKept
from test_torn_refresh import lines_of

START = datetime(2026, 1, 1)
FEED = {"delta.enableChangeDataFeed": "true"}


class Own(Sink):
    """`held` has the rows and the record, as a database would: it outlives the
    job. With `lose`, the next write lands and raises."""

    def __init__(self, held: dict[str, Any]):
        super().__init__("own")
        self.held, self.lose = held, False

    def contract(self, version=None):
        return self.held.get("record")

    def write(self, change):
        rows = Counter() if change.replace else self.held["rows"].copy()
        rows.update(_rows(change.inserts))
        rows.subtract(_rows(change.deletes))
        self.held.update(rows=+rows, record=change.contract)
        if self.lose:
            self.lose = False
            raise OSError("connection reset after the commit")


class Keeping(Own):
    keeps_retired = True


def _rows(table: pa.Table) -> list[tuple]:
    return [(r["hour"].hour, r["n"]) for r in table.to_pylist()]


def _hourly(source, drops: bool):
    @sv.transform(requires={"s": [sv.arrives_within("ts", timedelta(hours=2))] if drops else []})
    def hourly(s):
        return s.group_by(s.ts.truncate("h").name("hour")).aggregate(n=s.count())

    return hourly(source)


@sv.transform()
def copy(own):
    return own.select("hour", "n")


class Job:
    def __init__(self, path, drops: bool = True):
        self.source, self.out, self.drops = str(path / "s"), str(path / "copy"), drops
        self.held: dict[str, Any] = {}

    def put(self, *hours: int) -> None:
        ts = pa.array([START + timedelta(hours=h) for h in hours], pa.timestamp("us"))
        write_deltalake(self.source, pa.table({"ts": ts}), mode="append", configuration=FEED)

    def expire(self, before: int) -> None:
        DeltaTable(self.source).delete(f"ts < '{START + timedelta(hours=before)}'")

    def start(self) -> tuple[Any, Any, Own]:
        """The stored node, a node reading it, and its sink, in a new process."""
        sink = (Keeping if self.drops else Own)(self.held)
        node = _hourly(DeltaSource(self.source, name="s"), self.drops).write(sink)
        return node, copy(node).write(DeltaSink(self.out)), sink

    def stored(self) -> list[tuple]:
        return sorted(self.held["rows"].elements())

    def copied(self) -> list[tuple]:
        return sorted(_rows(DeltaTable(self.out).to_pyarrow_table()))


@pytest.mark.parametrize("drops", [True, False], ids=["drops buckets", "keeps them"])
@pytest.mark.parametrize("batch_first", [False, True], ids=["retried", "moved on"])
def test_a_lost_acknowledgement_reaches_the_node_that_reads_the_sink(tmp_path, drops, batch_first):
    """#5873: the retry gave the reading node the open buckets alone, or, after
    another batch, that batch without the one before."""
    job = Job(tmp_path, drops)
    job.put(0, 1, 5)
    _node, reads, sink = job.start()
    reads.refresh()
    assert job.copied() == job.stored() == [(0, 1), (1, 1), (5, 1)]
    job.put(5)
    sink.lose = True
    with pytest.raises(OSError, match="after the commit"):
        reads.refresh()
    if not batch_first:
        reads.refresh()
        assert job.copied() == job.stored() == [(0, 1), (1, 1), (5, 2)]
    job.put(6)
    reads.refresh()
    assert job.copied() == job.stored() == [(0, 1), (1, 1), (5, 2), (6, 1)]


@pytest.mark.parametrize("racing", [False, True], ids=["before", "during"])
def test_another_jobs_same_commit_reaches_the_node_that_reads_the_sink(tmp_path, racing):
    """Another job wrote this state first, before the refresh or during its
    write, so this one writes nothing; its reading node lost the final buckets."""
    job = Job(tmp_path)
    job.put(0, 1, 5)
    node, reads, sink = job.start()
    other, _reads, _sink = job.start()
    reads.refresh()
    other.refresh()
    job.put(5)
    if racing:
        write = sink.write

        def late(change):
            sink.write = write
            other.refresh()
            raise ConcurrentWriteError("another job committed first")

        sink.write = late
    else:
        other.refresh()
    reads.refresh()
    assert node.sink is sink
    assert job.copied() == job.stored() == [(0, 1), (1, 1), (5, 2)]


def _expired_job(path) -> Job:
    """A job whose sink alone has 0:00, which the source expired."""
    job = Job(path)
    job.put(0, 1, 5)
    node, _reads, _sink = job.start()
    node.refresh()
    job.expire(1)
    node.refresh()
    assert job.stored() == [(0, 1), (1, 1), (5, 1)]
    return job


@pytest.mark.parametrize("record", ["counted", "no count", "0.11's"])
def test_a_restart_never_replaces_final_buckets_the_source_lost(tmp_path, record):
    """#5865: the restarted job computed the buckets from what the source still
    has, and replaced the sink with them."""
    job = _expired_job(tmp_path)
    kept = job.held["record"].retention
    assert kept is not None and kept["expired"] == 1
    if record != "counted":
        old = {"retention": None, "sverify": "0.11.0"}
        new = {"retention": {**kept, "expired": None}}
        job.held["record"] = replace(job.held["record"], **(old if record == "0.11's" else new))
    want = job.stored()
    job.put(6)
    for _again in range(2):
        node, _reads, _sink = job.start()
        for _retry in range(2):
            with pytest.raises(SinkKept, match="that the sources had expired"):
                node.refresh()
            assert job.stored() == want


def test_a_running_job_goes_on_from_its_own_write(tmp_path):
    """Its record counts an expired row too, but it changes the sink's rows and
    replaces none."""
    job = Job(tmp_path)
    job.put(0, 1, 5)
    node, _reads, _sink = job.start()
    node.refresh()
    job.expire(1)
    node.refresh()
    assert job.held["record"].retention["expired"] == 1
    job.put(6)
    with warnings.catch_warnings():
        warnings.simplefilter("error", SverifyWarning)
        assert [w.mode for w in node.refresh().writes] == ["update"]
    assert job.stored() == [(0, 1), (1, 1), (5, 1), (6, 1)]


def test_a_restart_replaces_final_buckets_the_source_still_has(tmp_path):
    job = Job(tmp_path)
    job.put(0, 1, 5)
    job.start()[0].refresh()
    assert job.held["record"].retention["final_through"] is not None
    job.put(6)
    with pytest.warns(SverifyWarning, match="a write replaces all rows of the sink"):
        job.start()[0].refresh()
    assert job.stored() == [(0, 1), (1, 1), (5, 1), (6, 1)]


def test_a_restart_at_the_recorded_state_goes_on(tmp_path):
    """It writes nothing, and what it writes later still counts the rows the
    source had expired before, so the next restart stops too."""
    job = _expired_job(tmp_path)
    node, _reads, _sink = job.start()
    assert [w.mode for w in node.refresh().writes] == ["skipped"]
    job.put(6)
    node.refresh()
    want = [(0, 1), (1, 1), (5, 1), (6, 1)]
    assert job.stored() == want
    assert job.held["record"].retention["expired"] == 1
    job.put(6)
    with pytest.raises(SinkKept, match="its record counts 1 of their rows"):
        job.start()[0].refresh()
    assert job.stored() == want


def test_a_restart_with_no_final_bucket_computes_the_sink_again(tmp_path):
    job = Job(tmp_path)
    job.put(4, 5)
    job.start()[0].refresh()
    job.put(5)
    job.start()[0].refresh()
    assert job.stored() == [(4, 1), (5, 2)]


def _torn_after_an_expiry(path, vacuumed: bool) -> tuple[Job, Any]:
    """A job whose source expired 0:00, a final bucket, after the sink's last commit,
    and whose next refresh a fault stopped part-way. With `vacuumed`, the source can't be
    read at the version that the sink's record names."""
    job = Job(path)
    job.put(0, 1, 5)
    node, _reads, _sink = job.start()
    node.refresh()
    kept = job.held["record"].retention
    assert kept["final_through"] is not None and kept["expired"] == 0
    job.expire(1)
    job.put(6)
    assert lines_of({"back"}, 2, node.refresh, fails=True)
    if vacuumed:
        DeltaTable(job.source).vacuum(0, dry_run=False, enforce_retention_duration=False)
    assert job.stored() == [(0, 1), (1, 1), (5, 1)]
    return job, node


@pytest.mark.parametrize("vacuumed", [False, True], ids=["readable", "vacuumed"])
def test_a_torn_job_ends_as_a_restarted_one_where_a_final_bucket_expired(tmp_path, vacuumed):
    """Ruling 634: both compute the node again from what the source has now. A bucket
    that expired since the last commit is lost from the sink, with a warning, which is
    the limit of ruling 573, A3."""
    ends = []
    for how in ("torn", "restarted"):
        (tmp_path / how).mkdir()
        job, node = _torn_after_an_expiry(tmp_path / how, vacuumed)
        if how == "restarted":
            node = job.start()[0]
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            done = node.refresh()
        said = [str(w.message) for w in caught if w.category is SverifyWarning]
        ends.append((job.stored(), said))
        if how == "torn":
            assert "started over, as the last refresh stopped part-way" in done["own"].started
    assert ends[0] == ends[1]
    rows, said = ends[0]
    assert rows == [(1, 1), (5, 1), (6, 1)]
    assert len(said) == 1 and "sources expired since the last commit are lost from it" in said[0]


RESTART = "If no source has a new version since the sink's last commit .*restart the job"


def torn_after_the_write(path) -> tuple[Job, Any]:
    """A job, and its node: the sink has the last write, and a fault came as the job
    dropped the final buckets from its own state."""
    for nth in range(1, 60):
        (root := path / str(nth)).mkdir()
        job = Job(root)
        job.put(0, 1, 5)
        node, _reads, _sink = job.start()
        node.refresh()
        job.expire(1)
        job.put(9)  # 5:00 is final now, and leaves the state
        drops = lines_of({"_drop_final"}, nth, node.refresh)
        assert drops, "no line of `_drop_final` leaves the state torn"
        if node._stage.pipe.torn:
            break
    assert job.stored() == [(0, 1), (1, 1), (5, 1), (9, 1)]
    assert job.held["record"].retention["expired"] == 1
    return job, node


def test_a_job_that_a_fault_stopped_after_the_write_goes_on_after_a_restart(tmp_path):
    """#6429: the restarted job finds nothing new, and goes on."""
    job, node = torn_after_the_write(tmp_path)
    want = job.stored()
    with pytest.raises(SinkKept, match=RESTART):
        node.refresh()
    node = job.start()[0]
    node.refresh()
    assert job.stored() == want
    job.put(10)
    node.refresh()
    assert job.stored() == [*want, (10, 1)]


def test_a_compaction_of_the_source_is_a_new_version_too(tmp_path):
    """As the message says: no row has changed, and the restarted job stops."""
    job, _node = torn_after_the_write(tmp_path)
    want, version = job.stored(), DeltaTable(job.source).version()
    DeltaTable(job.source).optimize.compact()
    assert DeltaTable(job.source).version() > version
    with pytest.raises(SinkKept, match="Write the node to a new sink"):
        job.start()[0].refresh()
    assert job.stored() == want


def test_a_restart_stops_too_where_the_source_has_changed(tmp_path):
    """The same fault, before the write of a new row: a new sink is the way on."""
    job = Job(tmp_path)
    job.put(0, 1, 5)
    node, _reads, _sink = job.start()
    node.refresh()
    job.expire(1)
    node.refresh()
    assert job.held["record"].retention["expired"] == 1
    want = job.stored()
    job.put(6)
    assert lines_of({"back"}, 2, node.refresh, fails=True)
    with pytest.raises(SinkKept, match=f"{RESTART}.* write the node to a new sink"):
        node.refresh()
    with pytest.raises(SinkKept, match="Write the node to a new sink"):
        job.start()[0].refresh()
    assert job.stored() == want


def _create_again(job: Job, *hours: int) -> None:
    shutil.rmtree(job.source)
    job.put(*hours)


@pytest.mark.parametrize("hours", [(5, 5), (5, 6), (5, 9), (6,)], ids=str)
def test_a_running_job_goes_on_where_no_bucket_was_final_and_its_source_is_new(tmp_path, hours):
    """#6275: it stopped with a `ValueError` over final buckets that the sink didn't have."""
    job = Job(tmp_path)
    job.put(5)
    _node, reads, _sink = job.start()
    reads.refresh()
    assert job.held["record"].retention["final_through"] is None
    _create_again(job, *hours)
    reads.refresh()
    want = sorted(Counter(hours).items())
    assert job.copied() == job.stored() == want
    job.put(9)
    reads.refresh()
    want = sorted(Counter([*hours, 9]).items())
    assert job.copied() == job.stored() == want


def test_a_running_job_stops_over_final_buckets_where_its_source_is_new(tmp_path):
    job = Job(tmp_path)
    job.put(0, 1, 5)
    node, _reads, _sink = job.start()
    node.refresh()
    want = job.stored()
    _create_again(job, 5, 6)
    for _again in range(2):
        with pytest.raises(SinkKept, match="final buckets"):
            node.refresh()
        assert job.stored() == want


@pytest.mark.parametrize("record", ["counted", "0.11's"])
def test_a_restarted_reader_keeps_the_final_buckets(tmp_path, record):
    """The restarted process has the open buckets of the sink, and no way to
    read the others: the reading node dropped them from its own sink."""
    job = Job(tmp_path)
    job.put(0, 1, 5)
    _node, reads, _sink = job.start()
    reads.refresh()
    job.expire(1)
    reads.refresh()
    want = [(0, 1), (1, 1), (5, 1)]
    assert job.copied() == job.stored() == want
    if record != "counted":
        job.held["record"] = replace(job.held["record"], retention=None, sverify="0.11.0")
    node, reads, _sink = job.start()
    for _retry in range(2):
        with pytest.raises(RuntimeError, match="final buckets that this process doesn't have"):
            reads.refresh()
    job.put(6)
    node.refresh()
    assert job.stored() == [*want, (6, 1)]
    with pytest.raises(RuntimeError, match="final buckets that this process doesn't have"):
        reads.refresh()
    assert job.copied() == want


def test_a_restarted_reader_goes_on_where_the_source_has_every_bucket(tmp_path):
    job = Job(tmp_path)
    job.put(0, 1, 5)
    job.start()[1].refresh()
    _node, reads, _sink = job.start()
    reads.refresh()
    job.put(6)
    reads.refresh()
    assert job.copied() == job.stored() == [(0, 1), (1, 1), (5, 1), (6, 1)]


def test_a_node_that_reads_the_sink_later_misses_no_bucket(tmp_path):
    """The process has the final buckets that its view dropped before any node read them."""
    job = Job(tmp_path)
    job.put(0, 1, 5)
    sink = Keeping(job.held)
    node = _hourly(DeltaSource(job.source, name="s"), True).write(sink)
    node.refresh()
    job.put(6)
    node.refresh()
    reads = copy(node).write(DeltaSink(job.out))
    reads.refresh()
    assert job.copied() == job.stored() == [(0, 1), (1, 1), (5, 1), (6, 1)]


@pytest.mark.parametrize("moved", [False, True], ids=["same state", "another job wrote"])
def test_a_node_computed_again_in_one_process_keeps_the_final_buckets(tmp_path, moved):
    """A check that fires drops the node's state. Computed again, it lacks the rows
    that the source expired, and the reading node deleted their buckets."""
    job = Job(tmp_path)
    job.put(0, 1, 5)
    node, reads, _sink = job.start()
    other, _reads, _other_sink = job.start()
    reads.refresh()
    other.refresh()
    job.expire(1)
    reads.refresh()
    other.refresh()
    node._stage = None
    if moved:
        job.put(5)
        other.refresh()
        with pytest.raises(RuntimeError, match="final buckets that this process doesn't have"):
            reads.refresh()
        assert job.copied() == [(0, 1), (1, 1), (5, 1)]
        return
    reads.refresh()
    job.put(5)
    reads.refresh()
    assert job.copied() == job.stored() == [(0, 1), (1, 1), (5, 2)]
