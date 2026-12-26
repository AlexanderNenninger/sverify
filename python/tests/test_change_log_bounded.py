"""A source's change log drops what every reader has read (#1329, N6c).

`StaticSource.apply` and an `io.Source`'s reads log each change, so a node at
an older version gets exactly the change since. The log used to keep every
change since the source was built: memory in the driver that grew with the
input, beside the views' state in the engine. A pipeline now reports the
version it committed (`ChangeLog.consumed`), and the log drops the changes
every reader has. A reader that lags keeps its changes, and a reader older
than the log gets the whole table to diff. A node that resumes from its sink
needs the version its sink recorded, which the log keeps for it (#5356)."""

from __future__ import annotations

import gc

import pyarrow as pa
import pytest
from deltalake import DeltaTable
from ibis import _

import sverify as sv
from sverify._weighted import ChangeLog
from sverify.incremental import Changes
from sverify.io import Batch, DeltaSink, Sink, Source, StaticSource

pytestmark = pytest.mark.backend("duckdb")


def _rows(start: int, n: int) -> pa.Table:
    ids = list(range(start, start + n))
    return pa.table({"id": ids, "g": [i % 3 for i in ids]})


@sv.transform()
def per_group(t):
    return t.group_by("g").aggregate(n=_.count())


@sv.transform()
def ids(t):
    return t.select("id")


def _counts(node) -> dict[int, int]:
    return {r["g"]: r["n"] for r in node.to_arrow().to_pylist()}


def test_the_log_keeps_only_the_committed_change_once_every_reader_has_read():
    src = StaticSource(_rows(0, 3), name="t")
    node = src.pipe(per_group)
    node.refresh()
    for i in range(1, 21):
        src.apply(Changes(inserts=_rows(3 * i, 3)))
        node.refresh()
        assert [v for v, _ in src._log.entries] == [i]
    assert _counts(node) == {0: 21, 1: 21, 2: 21}


def test_a_lagging_reader_keeps_its_changes():
    src = StaticSource(_rows(0, 3), name="t")
    fast, slow = src.pipe(per_group), src.pipe(ids)
    fast.refresh()
    slow.refresh()
    for i in range(1, 6):
        src.apply(Changes(inserts=_rows(3 * i, 3)))
        fast.refresh()
    # `slow` read version 0: the five changes since are all kept for it.
    assert [v for v, _ in src._log.entries] == [1, 2, 3, 4, 5]
    report = slow.refresh()
    assert "replaced" not in str(report)
    assert sorted(r["id"] for r in slow.to_arrow().to_pylist()) == list(range(18))
    assert [v for v, _ in src._log.entries] == [5]


def test_a_reader_that_is_gone_holds_nothing():
    log: ChangeLog[str] = ChangeLog()

    class Reader:
        pass

    a, b = Reader(), Reader()
    for v in (1, 2, 3):
        log = log.plus(v, f"c{v}")
    log.consumed(b, 1)
    log.consumed(a, 3)
    assert [v for v, _ in log.entries] == [1, 2, 3]
    del b
    gc.collect()
    log.consumed(a, 3)
    # The change at the committed version stays, for the sink's cursor.
    assert [v for v, _ in log.entries] == [3]
    assert log.at(3) == "c3"
    assert log.since(1) is None  # older than the log: the whole table to diff
    assert log.since(3) == []


class Log(Source):
    """A log read by sequence number, whose cursor lasts across processes."""

    def __init__(self, entries):
        super().__init__("payments", assumes="entries are only appended")
        self.entries = entries

    def read(self, since):
        new = self.entries[since or 0 :]
        if not new:
            return None
        return Batch(table=pa.Table.from_pylist(new), cursor=len(self.entries))

    def restore(self, cursor):
        return pa.Table.from_pylist(self.entries[:cursor])


def _entry(i: int) -> dict:
    return {"id": i, "g": i % 3}


def _ids(path) -> list[int]:
    return sorted(r["id"] for r in DeltaTable(str(path)).to_pyarrow_table().to_pylist())


def test_a_rebuild_starts_from_what_the_sink_recorded(tmp_path, monkeypatch):
    log = [_entry(i) for i in range(3)]
    src = Log(log)
    node = ids(src).write(DeltaSink(str(tmp_path / "out")))
    node.refresh()
    log += [_entry(3), _entry(4)]
    real = DeltaSink._commit
    monkeypatch.setattr(DeltaSink, "_commit", lambda self: (_ for _ in ()).throw(OSError("down")))
    with pytest.raises(OSError, match="down"):
        node.refresh()
    monkeypatch.setattr(DeltaSink, "_commit", real)
    # The pipeline committed past the sink's version, then the stage is
    # dropped (as a run-time check that fires drops it): the next refresh
    # rebuilds from what the sink recorded, which the log must still keep.
    node._stage = None
    log += [_entry(5)]
    out = node.refresh()["out"]
    # Resumed, not recomputed: a stage loaded at the sink's versions would
    # raise, and fall back to a full recompute, had the log dropped them.
    assert out.started is not None and out.started.startswith("resumed from")
    assert _ids(tmp_path / "out") == list(range(6))


def test_a_lagging_reader_finds_its_cursor():
    log = [_entry(i) for i in range(3)]
    src = Log(log)

    class Reader:
        pass

    lagging, ahead = Reader(), Reader()
    first = src.latest()
    src.consumed(lagging, first)
    log.append(_entry(3))
    src.consumed(ahead, src.latest())
    # The source has read past `first`; a sink of the lagging reader records
    # the cursor read at `first`, which the log keeps.
    assert src._cursor_at(first) == 3


@pytest.mark.parametrize("order", [(0, 1, 2), (0, 0, 1, 1, 2), (0, 1, 0, 1, 2), (2, 1, 0)])
def test_the_log_goes_by_versions_and_not_by_calls(tmp_path, order):
    """Three nodes refreshed one by one after a restart, some of them again
    with nothing new: each resumes, and the log agrees with itself on what it
    keeps (ruling 530)."""
    log = [_entry(i) for i in range(3)]

    def job():
        src = Log(log)
        return src, [ids(src).write(DeltaSink(str(tmp_path / f"n{i}"))) for i in range(3)]

    for node in job()[1]:
        node.refresh()
    for i in (3, 4):
        log.append(_entry(i))
        src, nodes = job()
        started = {}
        for n in order:
            started.setdefault(n, str(nodes[n].refresh().nodes[0].started))
            state = src._state
            assert state is not None
            for v in range(max(state.log.floor, state.oldest), state.version + 1):
                since = state.log.since(v)
                assert since is not None
                held = src.snapshot(v).table.num_rows
                assert held + sum(e.inserts.num_rows for e in since) == state.table.num_rows
                assert src._cursor_at(v) == held or v == state.oldest
        assert all(s.startswith("resumed from") for s in started.values()), started
    for n in range(3):
        assert _ids(tmp_path / f"n{n}") == list(range(5))


@pytest.mark.parametrize("nodes", [2, 3])
def test_each_node_of_a_restarted_job_resumes(tmp_path, nodes):
    """The first node commits before the next one resumes. The log dropped the
    version that the others' sinks had recorded (#5356), so each was computed again,
    or stopped where its sink holds final time buckets."""
    log = [_entry(i) for i in range(3)]

    def job():
        src = Log(log)
        return sv.group(*(ids(src).write(DeltaSink(str(tmp_path / f"n{i}"))) for i in range(nodes)))

    job().refresh()
    for i in range(3, 6):
        log.append(_entry(i))
        started = [str(n.started) for n in job().refresh().nodes]
        assert all(s.startswith("resumed from") for s in started), started
    for i in range(nodes):
        assert _ids(tmp_path / f"n{i}") == list(range(6))


def test_a_restored_source_still_drops_what_every_node_has_read(tmp_path):
    """It keeps one commit more, for a node that resumes after the first."""
    log = [_entry(i) for i in range(3)]

    def job():
        src = Log(log)
        return src, [ids(src).write(DeltaSink(str(tmp_path / f"n{i}"))) for i in range(2)]

    sv.group(*job()[1]).refresh()
    src, nodes = job()
    for i in range(3, 13):
        log.append(_entry(i))
        sv.group(*nodes).refresh()
        assert src._state is not None and len(src._state.log.entries) <= 2


@pytest.mark.parametrize("again", [False, True])
def test_a_job_that_refreshes_its_nodes_one_by_one_resumes_each(tmp_path, again):
    """Also where the first one is refreshed `again`, with nothing new, before
    the second one is."""
    log = [_entry(i) for i in range(3)]

    def job():
        src = Log(log)
        return [ids(src).write(DeltaSink(str(tmp_path / f"n{i}"))) for i in range(2)]

    for node in job():
        node.refresh()
    log.append(_entry(3))
    first, second = job()
    assert str(first.refresh().nodes[0].started).startswith("resumed from")
    if again:
        first.refresh()
    assert str(second.refresh().nodes[0].started).startswith("resumed from")
    assert _ids(tmp_path / "n1") == [0, 1, 2, 3]


def test_a_restart_through_a_sink_without_a_source_of_its_own(tmp_path):
    """The second node reads the first one's rows in memory, whose versions
    restart with the process too; it is no source with a log of reads."""
    log, held = [_entry(i) for i in range(3)], {}

    class Memory(Sink):
        def contract(self, version=None):
            return held.get("record")

        def write(self, change):
            held["record"] = change.contract

    def job():
        middle = ids(Log(log)).write(Memory("middle"))
        return middle.pipe(sv.transform()(lambda middle: middle.filter(middle.id >= 0))).write(
            DeltaSink(str(tmp_path / "out"))
        )

    for i in (3, 4, 5):
        job().refresh()
        log.append(_entry(i))
    job().refresh()
    assert _ids(tmp_path / "out") == list(range(6))


def test_a_node_that_fails_first_still_resumes_later(tmp_path, monkeypatch):
    """The other one commits twice before it does."""
    from sverify import nodes as nodes_module

    log = [_entry(i) for i in range(3)]

    def job():
        src = Log(log)
        return src, [ids(src).write(DeltaSink(str(tmp_path / f"n{i}"))) for i in range(2)]

    sv.group(*job()[1]).refresh()
    src, nodes = job()
    build = nodes_module._Stage.build

    def failing(node, *args, **kw):
        if node is nodes[1]:
            raise OSError("down")
        return build(node, *args, **kw)

    monkeypatch.setattr(nodes_module._Stage, "build", staticmethod(failing))
    for i in (3, 4, 5):
        log.append(_entry(i))
        with pytest.raises(OSError, match="down"):
            sv.group(*nodes).refresh()
    monkeypatch.setattr(nodes_module._Stage, "build", staticmethod(build))
    log.append(_entry(6))
    started = [n.started for n in sv.group(*nodes).refresh().nodes]
    assert str(started[1]).startswith("resumed from"), started
    assert _ids(tmp_path / "n1") == list(range(7))
    # It is a reader like any other from then on: the log shrinks again.
    for i in (7, 8):
        log.append(_entry(i))
        sv.group(*nodes).refresh()
    assert src._state is not None and len(src._state.log.entries) <= 2
