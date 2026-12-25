"""sverify can't resume a stored node on its job's read, and the node's source no
longer returns what the stored rows came from (#5412, ruling 535). Where the node
can catch up from its own record it does (#5358, ruling 538, test_catch_up.py)."""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from sverify import nodes as stages
from sverify._unsupported import SverifyWarning
from sverify.io import Batch, DeltaSink, DeltaSource, Source, StaticSource, from_frame, from_query
from sverify.nodes import SinkKept

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402


class Events:
    """Rows with a growing `k` and a value, of which old ones are purged."""

    def __init__(self) -> None:
        self.rows = {k: k for k in range(1, 11)}

    def since(self, k: Any) -> pa.Table:
        ks = [x for x in sorted(self.rows) if k is None or x > k]
        return pa.table(
            {"k": pa.array(ks, pa.int64()), "v": pa.array([self.rows[x] for x in ks], pa.int64())}
        )

    def purge(self, last: int) -> None:
        self.rows = {k: v for k, v in self.rows.items() if k > last}


class Own(Source):
    def __init__(self, events: Events) -> None:
        super().__init__("events", assumes="k only grows")
        self.events = events

    def read(self, since: Any) -> Batch | None:
        new = self.events.since(since)
        return Batch(table=new, cursor=max(new["k"].to_pylist(), default=since))

    def restore(self, cursor: Any) -> Any:
        table = self.events.since(None)
        return table.filter(pa.array([k <= cursor for k in table["k"].to_pylist()]))


def query(events: Events) -> Source:
    return from_query(events.since, cursor_on="k", name="events")


def keep(e: Any) -> Any:
    return e.select("k", "v")


def totals(e: Any) -> Any:
    return e.group_by(par=e.k % 2).aggregate(s=e.v.sum(), n=e.count())


def average(e: Any) -> Any:
    return e.group_by(par=e.k % 2).aggregate(a=e.v.mean())


def held(path: Path) -> list[tuple[Any, ...]]:
    return sorted(tuple(r.values()) for r in DeltaTable(str(path)).to_pyarrow_table().to_pylist())


class Job:
    """A projection and `node` over one source, refreshed one at a time. The
    projection is a read behind, so after a restart the source goes back to
    its read, and the record of `node` is of another one."""

    def __init__(self, tmp: Path, node: Any, source: Any = query, first: str = "a") -> None:
        self.tmp, self.node, self.source = tmp, node, source
        self.first, self.other = first, "b" if first == "a" else "a"
        self.out = tmp / self.other
        self.events = Events()
        nodes = self.start()
        for n in "ab":
            nodes[n].refresh()
        self.events.rows[11] = 11
        nodes[self.other].refresh()
        self.stored = held(self.out)

    def start(self, own: bool = False) -> dict[str, Any]:
        source = self.source(self.events)
        out: dict[str, Any] = {}
        for n in "ab":
            step = keep if n == self.first else self.node
            read = self.source(self.events) if own else source
            out[n] = read.pipe(step).write(DeltaSink(str(self.tmp / n)))
        return out

    def restart(self, own: bool = False, purge: int = 0) -> Any:
        """`node` in a new process, once the projection has read a new row, and
        with `purge`, the source has then dropped the rows up to that one."""
        self.events.rows[12] = 12
        nodes = self.start(own)
        nodes[self.first].refresh()
        self.events.purge(purge)
        return nodes[self.other]


NODES = pytest.mark.parametrize("node", [keep, totals], ids=lambda f: f.__name__)
SOURCES = pytest.mark.parametrize("source", [query, Own])


@SOURCES
@NODES
@pytest.mark.parametrize("first", ["a", "b"])
def test_purged_rows_stop_the_recompute(tmp_path: Path, source: Any, node: Any, first: str) -> None:
    """A total lost rows, or a projection would write rows a second time: those
    that the job had read and that left the source before this node's turn."""
    job = Job(tmp_path, node, source, first)
    if node is totals:
        job.events.purge(5)
    again = job.restart(purge=5)
    for _ in range(2):
        with pytest.raises(SinkKept, match="no longer returns rows that they came from") as e:
            again.refresh()
        assert e.value.rows is not None and e.value.rows.num_rows == (5 if node is keep else 2)
        assert held(job.out) == job.stored


@SOURCES
@NODES
def test_without_a_purge_it_catches_up(tmp_path: Path, source: Any, node: Any) -> None:
    """New data changes a total, and stops nothing."""
    job = Job(tmp_path, node, source)
    again = job.restart()
    with warnings.catch_warnings():
        warnings.simplefilter("error", SverifyWarning)
        started = str(again.refresh().nodes[0].started)
    assert started.startswith("resumed"), started
    assert "caught up from its own record" in started
    want = [(k, k) for k in range(1, 13)] if node is keep else [(0, 42, 6), (1, 36, 6)]
    assert held(job.out) == want


def test_a_row_changed_in_place_stops_it(tmp_path: Path) -> None:
    job = Job(tmp_path, totals)
    job.events.rows[4] = 44  # in the group that row 12 changes
    with pytest.raises(SinkKept, match="or rows below the cursor, or the sink, were changed"):
        job.restart().refresh()


def test_a_projection_does_not_see_a_row_changed_in_place(tmp_path: Path) -> None:
    """As in any resume: the source says that its rows only grow, and no new row
    touches this one, so the sink keeps it as it was."""
    job = Job(tmp_path, keep)
    job.events.rows[3] = 33
    job.restart().refresh()
    assert held(job.out) == [(k, k) for k in range(1, 13)]


def test_a_source_of_its_own_resumes_after_the_fact(tmp_path: Path) -> None:
    """The way on that the message names."""
    job = Job(tmp_path, keep)
    with pytest.raises(SinkKept, match="source object of its own"):
        job.restart(purge=5).refresh()
    again = job.restart(own=True)
    assert str(again.refresh().nodes[0].started).startswith("resumed")
    assert [r[0] for r in held(job.out)] == list(range(1, 13))


def test_an_average_can_hide_the_purge(tmp_path: Path) -> None:
    """A documented limit, not the right result (ruling 533, R2): both groups
    average 6, and so does the one row that is left of each."""
    job = Job(tmp_path, average)
    assert dict(job.stored) == {0: 6.0, 1: 6.0}
    job.events.rows = {6: 6, 11: 6}
    job.restart().refresh()
    assert dict(held(job.out)) == {0: 9.0, 1: 6.0}  # right: 7.0 and 6.0


def test_a_table_in_memory_beside_it_cannot_be_compared(tmp_path: Path) -> None:
    """It is another one now, so the rows are counted against the result."""
    events, held_now = Events(), [pa.table({"w": pa.array([1], pa.int64())})]

    @sv.transform()
    def crossed(events: Any, names: Any) -> Any:
        return events.cross_join(names).select("k", "w")

    def start() -> list[Any]:
        source = query(events)
        return [
            source.pipe(keep).write(DeltaSink(str(tmp_path / "a"))),
            crossed(source, StaticSource(held_now[0], name="names")).write(
                DeltaSink(str(tmp_path / "b"))
            ),
        ]

    first, second = start()
    first.refresh()
    second.refresh()
    events.rows[11] = 11
    second.refresh()
    events.purge(5)
    events.rows[12] = 12
    held_now[0] = pa.table({"w": pa.array([2], pa.int64())})
    first, second = start()
    first.refresh()
    with pytest.warns(SverifyWarning, match="not in the result"):
        started = str(second.refresh().nodes[0].started)
    assert "11 of them not in the result" in started


def test_a_table_beside_it_without_the_version_cannot_be_compared(tmp_path: Path) -> None:
    """The version of the record was vacuumed."""
    events, names = Events(), str(tmp_path / "names")
    write_deltalake(names, pa.table({"w": pa.array([1], pa.int64())}))

    @sv.transform()
    def crossed(events: Any, names: Any) -> Any:
        return events.cross_join(names).select("k", "w")

    def start() -> list[Any]:
        source = query(events)
        return [
            source.pipe(keep).write(DeltaSink(str(tmp_path / "a"))),
            crossed(source, DeltaSource(names)).write(DeltaSink(str(tmp_path / "b"))),
        ]

    first, second = start()
    first.refresh()
    second.refresh()
    events.rows[11] = 11
    second.refresh()
    events.purge(5)
    events.rows[12] = 12
    write_deltalake(names, pa.table({"w": pa.array([2], pa.int64())}), mode="overwrite")
    DeltaTable(names).vacuum(0, dry_run=False, enforce_retention_duration=False)
    first, second = start()
    first.refresh()
    with pytest.warns(SverifyWarning, match="11 of them not in the result"):
        second.refresh()


def test_a_comparison_that_fails_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Such as the engine out of memory: the next refresh may compare."""
    job = Job(tmp_path, keep)
    again = job.restart(purge=5)
    load = stages._Stage._load

    def fails(node: Any, leaves: Any, versions: Any, engine: Any, resume: Any, *a: Any, **kw: Any):
        if resume is not None:
            raise RuntimeError("Out of Memory Error")
        return load(node, leaves, versions, engine, resume, *a, **kw)

    monkeypatch.setattr(stages._Stage, "_load", staticmethod(fails))
    with pytest.raises(MemoryError, match="nothing was committed") as e:
        again.refresh()
    assert "A source object of its own for this node avoids" in e.value.__notes__[0]
    assert held(job.out) == job.stored
    monkeypatch.undo()
    with pytest.raises(SinkKept):
        again.refresh()
    assert held(job.out) == job.stored


def test_a_source_that_lost_its_cursor_cannot_be_compared(tmp_path: Path) -> None:
    class Truncated(Own):
        gone = False

        def restore(self, cursor: Any) -> Any:
            return None if Truncated.gone else super().restore(cursor)

    job = Job(tmp_path, keep, Truncated)
    job.events.purge(5)
    Truncated.gone = True
    with pytest.warns(SverifyWarning, match="5 of them not in the result"):
        started = str(job.restart().refresh().nodes[0].started)
    assert "could not resume" in started
    assert "5 of them not in the result" in started


def test_a_source_read_whole_is_not_concerned(tmp_path: Path) -> None:
    def whole(events: Events) -> Source:
        return from_frame(lambda: events.since(None), name="events")

    job = Job(tmp_path, keep, whole)
    job.events.purge(5)
    job.restart().refresh()
    assert [r[0] for r in held(job.out)] == list(range(6, 13))
