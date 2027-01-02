"""Two jobs that read one source with a cursor and write one sink (#4315,
ruling 526). Each numbers its own reads, so at one version either may have
read rows the other hasn't: the cursor names what a job read, and a job that
finds another one's read in its sink starts over from it."""

import random
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable
from ibis import _

import sverify as sv
from sverify.errors import ConcurrentWriteError, PreconditionError
from sverify.io import Batch, DeltaSink, Sink, Source, from_files, from_query


def keep(events):
    return events.filter(events.k > 0)


def totals(events):
    return events.group_by(par=events.k % 2).aggregate(s=events.k.sum(), n=events.count())


def ints(values) -> pa.Table:
    return pa.table({"k": pa.array(list(values), pa.int64())})


def held(out) -> list[tuple]:
    rows = DeltaTable(str(out)).to_pyarrow_table().to_pylist()
    return sorted(tuple(r.values()) for r in rows)


class Shelf(Source):
    """Batches by name, shared by the jobs. A job reads those in `sees`; its
    cursor is their names."""

    _forgets = False  # the shelf keeps every batch

    def __init__(self, shelf: dict[str, Any], sees=(), to_table=ints, restores=True):
        super().__init__("events", schema=to_table([]).schema)
        self.shelf, self.sees, self.to_table = shelf, set(sees), to_table
        self.restores = restores

    def rows(self, names):
        return self.to_table([v for n in sorted(names) for v in self.shelf[n]])

    def read(self, since):
        new = self.sees - set(since or [])
        return Batch(table=self.rows(new), cursor=sorted(set(since or []) | new)) if new else None

    def restore(self, cursor):
        return self.rows(cursor) if cursor and self.restores else None


SHELF = {"a": [1], "b": [2], "c": [4], "d": [8]}


class Memory(Sink):
    """A table that only its writes change, and that no job can read back."""

    def __init__(self, table: dict[str, Any]):
        super().__init__("out")
        self.table = table

    def contract(self, version=None):
        return self.table.get("record")

    def write(self, change):
        rows = [] if change.replace else self.table["rows"]
        gone = change.deletes.to_pylist()
        self.table["rows"] = [r for r in rows if r not in gone] + change.inserts.to_pylist()
        self.table["record"] = change.contract


class Keeping(Memory):
    keeps_retired = True


@pytest.mark.parametrize("node", [keep, totals])
@pytest.mark.parametrize("kind", ["files", "query"])
def test_a_job_that_read_more_at_once_loses_no_row(tmp_path, kind, node):
    """The report: P reads b, then Q reads b and c together. Both numbered
    their read 2, and Q skipped its write."""
    arrived: list[int] = []
    (tmp_path / "in").mkdir()

    def add(k):
        arrived.append(k)
        pq.write_table(ints([k]), tmp_path / "in" / f"{k}.parquet")

    def since(k):
        return ints(v for v in arrived if k is None or v > k)

    def job() -> Any:
        if kind == "files":
            source = from_files(str(tmp_path / "in"), name="events")
        else:
            source = from_query(since, cursor_on="k", name="events")
        return source.pipe(node).write(DeltaSink(str(tmp_path / "out")))

    add(1)
    p, q = job(), job()
    p.refresh()
    q.refresh()
    add(2)
    p.refresh()
    add(4)
    started = q.refresh().nodes[0].started
    assert started is not None and started.startswith("resumed from"), started
    assert "started over, as another job wrote" in started
    want = {keep: [(1,), (2,), (4,)], totals: [(0, 6, 2), (1, 1, 1)]}
    assert held(tmp_path / "out") == want[node]
    add(8)
    p.refresh()
    want = {keep: [(1,), (2,), (4,), (8,)], totals: [(0, 14, 3), (1, 1, 1)]}
    assert held(tmp_path / "out") == want[node]
    assert q.refresh().nodes[0].write.mode == "skipped"
    assert job().refresh(audit=True).nodes[0].write.mode == "skipped"


def _two(tmp_path, sink=None, sees=("a",)) -> tuple[Any, Any, Any, Any]:
    sink = sink or (lambda: DeltaSink(str(tmp_path / "out")))
    ps, qs = Shelf(SHELF, sees), Shelf(SHELF, sees)
    return ps, ps.pipe(keep).write(sink()), qs, qs.pipe(keep).write(sink())


def test_two_reads_neither_of_which_holds_the_other_both_stay(tmp_path):
    ps, p, qs, q = _two(tmp_path)
    p.refresh()
    q.refresh()
    ps.sees, qs.sees = {"a", "b"}, {"a", "c"}
    p.refresh()
    q.refresh()
    assert held(tmp_path / "out") == [(1,), (2,), (4,)]


def test_the_slower_job_does_not_take_the_sink_back(tmp_path):
    ps, p, qs, q = _two(tmp_path)
    p.refresh()
    q.refresh()
    ps.sees, qs.sees = {"a", "b", "c"}, {"a", "b"}
    p.refresh()
    assert q.refresh().nodes[0].write.mode == "skipped"
    assert held(tmp_path / "out") == [(1,), (2,), (4,)]


def test_one_read_at_two_numbers_is_one_state(tmp_path):
    """P read b and c one after the other, Q both at once: Q skips, without
    starting over, and numbers its next read above P's."""
    ps, p, qs, q = _two(tmp_path)
    p.refresh()
    q.refresh()
    for names in ({"a", "b"}, {"a", "b", "c"}):
        ps.sees = names
        p.refresh()
    qs.sees = {"a", "b", "c"}
    entry: Any = q.refresh().nodes[0]
    assert entry.write.mode == "skipped" and entry.started is None
    qs.sees = {"a", "b", "c", "d"}
    assert q.refresh().nodes[0].write.mode == "merge"
    assert held(tmp_path / "out") == [(1,), (2,), (4,), (8,)]


def test_two_first_writes_of_different_reads(tmp_path):
    """Q started on an empty place and P wrote it first: both are at v1."""
    ps, p, qs, q = _two(tmp_path)
    qs.sees = {"a", "b"}
    commit = q.sink._commit
    q.sink._commit = lambda: (p.refresh(), commit())[1]
    entry = q.refresh().nodes[0]
    assert "started over" in str(entry.started)
    assert held(tmp_path / "out") == [(1,), (2,)]


def test_a_commit_during_the_refresh_is_not_written_over(tmp_path):
    ps, p, qs, q = _two(tmp_path)
    p.refresh()
    q.refresh()
    ps.sees, qs.sees = {"a", "b"}, {"a", "c"}
    commit = q.sink._commit
    q.sink._commit = lambda: (p.refresh(), commit())[1]
    entry = q.refresh().nodes[0]
    assert "started over" in str(entry.started)
    assert held(tmp_path / "out") == [(1,), (2,), (4,)]


def test_the_other_nodes_of_the_source_start_over_too(tmp_path):
    """Only one of Q's two sinks was written by P. The source restarts at its
    cursor, so the node beside it resumes from its own sink, whose record is
    of another read."""
    ps, p, qs, q = _two(tmp_path)
    beside = qs.pipe(totals).write(DeltaSink(str(tmp_path / "beside")))
    both = sv.group(q, beside)
    p.refresh()
    both.refresh()
    qs.sees = {"a", "c"}
    beside.refresh()
    ps.sees = {"a", "b"}
    p.refresh()
    qs.sees = {"a", "b", "c"}
    both.refresh()
    assert held(tmp_path / "out") == [(1,), (2,), (4,)]
    assert held(tmp_path / "beside") == [(0, 6, 2), (1, 1, 1)]
    qs.sees = {"a", "b", "c", "d"}
    beside.refresh()
    assert held(tmp_path / "beside") == [(0, 14, 3), (1, 1, 1)]


def test_a_restart_over_two_sinks_of_different_reads(tmp_path):
    """One job wrote `out` from a and b, another `beside` from a and c, both
    at v2: a job over both sinks resumes one, and the other catches up."""
    sources = [Shelf(SHELF, "a"), Shelf(SHELF, "a")]
    nodes = [
        s.pipe(f).write(DeltaSink(str(tmp_path / n)))
        for s, f, n in zip(sources, (keep, totals), ("out", "beside"), strict=True)
    ]
    for sees in ("a", "ab"), ("a", "ac"):
        source, node = sources.pop(0), nodes.pop(0)
        for names in sees:
            source.sees = set(names)
            node.refresh()
    before = DeltaTable(str(tmp_path / "beside")).version()
    source = Shelf(SHELF, "abc")
    both = sv.group(
        source.pipe(keep).write(DeltaSink(str(tmp_path / "out"))),
        source.pipe(totals).write(DeltaSink(str(tmp_path / "beside"))),
    )
    first, second = both.refresh().nodes
    assert str(first.started).startswith("resumed from")
    assert str(second.started).endswith("caught up from its own record")
    # One commit: the rows of b. Those of c, only its own record covered.
    assert DeltaTable(str(tmp_path / "beside")).version() == before + 1
    assert held(tmp_path / "out") == [(1,), (2,), (4,)]
    assert held(tmp_path / "beside") == [(0, 6, 2), (1, 1, 1)]


@pytest.mark.parametrize("sink", [Memory, Keeping])
def test_a_sink_nobody_reads_back_is_written_whole(tmp_path, sink):
    """The source restarts at the other job's cursor, so the replacement has
    both jobs' rows. `Keeping` holds no final bucket here."""
    table: dict[str, Any] = {}
    ps, p, qs, q = _two(tmp_path, lambda: sink(table))
    p.refresh()
    q.refresh()
    ps.sees, qs.sees = {"a", "b"}, {"a", "c"}
    p.refresh()
    q.refresh()
    assert sorted(r["k"] for r in table["rows"]) == [1, 2, 4]


T0 = datetime(2026, 11, 3)
HOURS = {"a": range(5), "b": [5], "c": [6], "d": [7]}


def times(hours) -> pa.Table:
    return pa.table({"ts": pa.array([T0 + timedelta(hours=h) for h in hours], pa.timestamp("us"))})


@sv.transform(requires={"events": [sv.arrives_within("ts", timedelta(hours=2))]})
def hourly(events):
    return events.group_by(events.ts.truncate("h").name("hour")).aggregate(n=events.count())


def _hourly(sink):
    source = Shelf(HOURS, "a", times)
    return source, source.pipe(hourly).write(sink)


def test_a_sink_with_final_buckets_keeps_them(tmp_path):
    ps, p = _hourly(DeltaSink(str(tmp_path / "out")))
    qs, q = _hourly(DeltaSink(str(tmp_path / "out")))
    p.refresh()
    q.refresh()
    ps.sees, qs.sees = {"a", "b"}, {"a", "b", "c"}
    p.refresh()
    q.refresh()
    assert held(tmp_path / "out") == [(T0 + timedelta(hours=h), 1) for h in range(7)]


def test_a_sink_with_final_buckets_that_nobody_reads_back_takes_one_job():
    """Nothing can start over from it, and a replacement drops final buckets.
    A restart where one job runs alone goes on (`test_sink_two_jobs.py`)."""
    table: dict[str, Any] = {}
    ps, p = _hourly(Keeping(table))
    qs, q = _hourly(Keeping(table))
    p.refresh()
    q.refresh()
    ps.sees, qs.sees = {"a", "b"}, {"a", "b", "c"}
    p.refresh()
    before = list(table["rows"])
    for _again in range(2):
        with pytest.raises(ConcurrentWriteError, match="Let one job alone write such a sink"):
            q.refresh()
        assert table["rows"] == before


def test_a_source_that_cannot_restore_the_cursor_is_read_whole(tmp_path):
    """As at a restart: the node is computed again from what the source has."""
    ps, p, qs, q = _two(tmp_path)
    qs.restores = False
    p.refresh()
    q.refresh()
    ps.sees, qs.sees = {"a", "b"}, {"a", "b", "c"}
    p.refresh()
    q.refresh()
    assert held(tmp_path / "out") == [(1,), (2,), (4,)]


def test_an_empty_batch_is_no_other_job(tmp_path):
    """It moves the cursor and not the version: the job's own record then has
    an older cursor, and it goes on, also after a restart."""
    shelf = {**SHELF, "e": []}
    source = Shelf(shelf, "a")
    node: Any = source.pipe(keep).write(DeltaSink(str(tmp_path / "out")))
    node.refresh()
    source.sees = {"a", "e"}
    assert node.refresh().nodes[0].write.mode == "skipped"
    source.sees = {"a", "e", "b"}
    entry = node.refresh().nodes[0]
    assert entry.write.mode == "merge" and entry.started is None
    again = Shelf({**shelf, "f": []}, "abef").pipe(keep).write(DeltaSink(str(tmp_path / "out")))
    assert str(again.refresh().nodes[0].started).startswith("resumed from")
    assert held(tmp_path / "out") == [(1,), (2,)]


def test_a_source_that_forgets_leaves_such_a_sink_to_one_job(tmp_path):
    """Its node drops no bucket, but rows the source has forgotten since are
    in the sink alone."""
    table: dict[str, Any] = {}
    ps, p, qs, q = _two(tmp_path, lambda: Keeping(table))
    ps._forgets = qs._forgets = True
    p.refresh()
    q.refresh()
    ps.sees, qs.sees = {"a", "b"}, {"a", "c"}
    p.refresh()
    with pytest.raises(ConcurrentWriteError, match="Let one job alone write such a sink"):
        q.refresh()
    assert sorted(r["k"] for r in table["rows"]) == [1, 2]


class Unwritten(Shelf):
    """Its cursor has no JSON form, so no sink records it."""

    def read(self, since):
        batch = super().read(since)
        return None if batch is None else Batch(table=batch.table, cursor=frozenset(batch.cursor))


def test_contents_decide_where_the_cursor_cannot_be_recorded(tmp_path):
    """The digest is recorded in its place, as for a source that can't
    restore: Q numbers its read above P's and writes it."""
    sources = [Unwritten(SHELF, "a"), Unwritten(SHELF, "a")]
    ps, qs = sources
    p, q = (s.pipe(keep).write(DeltaSink(str(tmp_path / "out"))) for s in sources)
    p.refresh()
    q.refresh()
    ps.sees, qs.sees = {"a", "b"}, {"a", "b", "c"}
    p.refresh()
    q.refresh()
    assert held(tmp_path / "out") == [(1,), (2,), (4,)]
    ps.sees = {"a", "b", "c"}
    [w] = p.refresh().writes
    assert w.mode == "skipped"
    record = q.sink.contract()  # type: ignore[attr-defined]
    assert record.cursors == {} and set(record.digests) == {"events"}
    again = Unwritten(SHELF, "abc").pipe(keep).write(DeltaSink(str(tmp_path / "out")))
    assert str(again.refresh().nodes[0].started).startswith("resumed from")


class Whole(Shelf):
    """It can't restore: the digest of its contents is recorded."""

    restore = Source.restore


@pytest.mark.parametrize("source", [Shelf, Whole, Unwritten])
@pytest.mark.parametrize("restarted", [False, True])
def test_two_nodes_of_one_source_take_the_number_the_other_job_gave(tmp_path, source, restarted):
    """P read b and c in two refreshes, Q both in one. Q's first node finds
    its state in the sink under P's higher number, and takes it. The second
    node reads the source under that number too."""

    def job(sees):
        shelf = source(SHELF, sees)
        nodes = (
            shelf.pipe(f).write(DeltaSink(str(tmp_path / n)))
            for f, n in ((keep, "out"), (totals, "sums"))
        )
        return shelf, sv.group(*nodes)

    ps, p = job("a")
    qs, q = job("a")
    p.refresh()
    q.refresh()
    for sees in ("ab", "abc"):
        ps.sees = set(sees)
        p.refresh()
    if restarted:
        qs, q = job("abc")
    qs.sees = set("abc")
    assert {w.mode for w in q.refresh().writes} == {"skipped"}
    qs.sees = set("abcd")
    q.refresh()
    assert held(tmp_path / "out") == [(1,), (2,), (4,), (8,)]
    assert held(tmp_path / "sums") == [(0, 14, 3), (1, 1, 1)]


def test_a_node_resumes_after_the_run_numbered_its_source_anew(tmp_path):
    """Q starts over. While it writes `out`, P records the same read there
    under a higher number, and Q takes it. `hourly`, which resumes next, was
    stored at the lower number: the source has read that version, and serves it."""

    def job(sees):
        source = Shelf(HOURS, sees, times)
        first = source.pipe(lambda events: events.filter(events.ts.notnull()))
        return (
            source,
            first.write(DeltaSink(str(tmp_path / "out"))),
            source.pipe(hourly).write(DeltaSink(str(tmp_path / "hourly"))),
        )

    ps, p, p_hours = job("a")
    qs, q, q_hours = job("a")
    sv.group(p, p_hours).refresh()
    both = sv.group(q, q_hours)
    both.refresh()
    ps.sees = set("ab")
    sv.group(p, p_hours).refresh()  # both sinks at P's v2
    commit = q.sink._commit  # type: ignore[attr-defined]

    def raced():
        for sees in ("abc", "abcd"):
            ps.sees = set(sees)
            p.refresh()  # `out` alone, at v3 and v4
        q.sink._commit = commit  # type: ignore[attr-defined]
        return commit()

    qs.sees = set("abcd")  # Q starts over at P's v2, and reads c and d as v3
    q.sink._commit = raced  # type: ignore[attr-defined]
    both.refresh()
    want = [(T0 + timedelta(hours=h), 1) for h in range(8)]
    assert held(tmp_path / "hourly") == want
    both.refresh()
    assert held(tmp_path / "hourly") == want
    assert [r[0] for r in held(tmp_path / "out")] == [w[0] for w in want]


class Latest(Source):
    """The last of `tables` as a snapshot, which the cursor counts."""

    def __init__(self, name: str, tables: list[list[Any]]):
        super().__init__(name, schema=ints([]).schema)
        self.tables = tables

    def read(self, since):
        n = len(self.tables)
        return None if since == n else Batch(table=ints(self.tables[-1]), cursor=n, kind="snapshot")

    def restore(self, cursor):
        return ints(self.tables[cursor - 1])


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_source_gives_each_version_it_keeps(engine, monkeypatch):
    """A row that one batch added and a later one removed had no row to undo (#7096)."""
    pytest.importorskip(f"sverify_{engine}")
    monkeypatch.setenv("SVERIFY_ENGINE", engine)
    draw = random.Random(7096)
    source, read = Latest("t", []), {}
    for _step in range(12):
        # Few values, so that rows repeat, leave and come back; some tables are empty.
        source.tables.append(draw.choices([None, 1, 2, 3], k=draw.randrange(5)))
        read[source.latest()] = Counter(source.tables[-1])
    assert len(read) > 5
    for version, rows in read.items():
        assert Counter(source.snapshot(version).table["k"].to_pylist()) == rows, version


@pytest.mark.parametrize("query", [lambda t: t.select("k"), totals], ids=["rows", "groups"])
def test_a_node_resumes_after_a_refused_batch_was_corrected(tmp_path, query):
    """The second node was computed again, and stopped with `SinkKept` over the row that
    the correction also removed (#7096)."""
    one: list[list[Any]] = [[1, 2]]
    two: list[list[Any]] = [[1, 2]]

    def group():
        a = Latest("a", one).pipe(sv.transform(requires={"a": [_.k >= 0]})(lambda a: a.select("k")))
        a = a.write(DeltaSink(str(tmp_path / "a")))
        both = a.pipe(lambda a, b: query(b.semi_join(a, "k")), b=Latest("b", two))
        return sv.group(a, both.write(DeltaSink(str(tmp_path / "b"))))

    group().refresh()
    job = group()
    for bad in (-1, -2):
        one.append([1, 2, bad])
        two.append([1, 2, 30, None])
        with pytest.raises(PreconditionError):
            job.refresh()
    one.append([1, 2, 3])
    two.append([1, 3])
    done = job.refresh()
    started = done.nodes[1].started or ""
    assert started.startswith("resumed from")
    assert "caught up" not in started  # from the job's own source
    assert held(tmp_path / "b") == ([(1,), (3,)] if query is not totals else [(1, 4, 2)])
