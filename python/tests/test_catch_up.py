"""A stored node whose record is of another read than its job's source goes on
from that record: it restores a copy of the source there and takes the
difference to the job's read as one change (#5358, ruling 538)."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify import nodes as stages
from sverify._unsupported import CheckFired
from sverify.errors import PreconditionError
from sverify.io import Batch, DeltaSink, Source, from_query
from sverify.nodes import AuditError, SinkKept
from test_own_source_forgot import held
from test_rounded_doubles import moved

pytest.importorskip("deltalake")
from deltalake import DeltaTable  # noqa: E402

DAY = datetime(2026, 11, 3)
CAUGHT = "caught up from its own record"


class Feed:
    """Rows by a growing `k`, with a value, a group and a time."""

    def __init__(self, *ks: int) -> None:
        self.rows: dict[int, int] = {}
        self.add(*ks)

    def add(self, *ks: int) -> None:
        self.rows |= {k: k for k in ks}

    def drop(self, *ks: int) -> None:
        for k in ks:
            del self.rows[k]

    def table(self, ks: Any) -> pa.Table:
        ks = sorted(ks)
        return pa.table(
            {
                "k": pa.array(ks, pa.int64()),
                "v": pa.array([self.rows[k] for k in ks], pa.int64()),
                "g": pa.array([k // 5 for k in ks], pa.int64()),
                "ts": pa.array([DAY + timedelta(minutes=30 * k) for k in ks], pa.timestamp("us")),
            }
        )

    def since(self, k: Any) -> pa.Table:
        return self.table(x for x in self.rows if k is None or x > k)


class Counted(Source):
    """A source of the user's own that counts its calls, and says with a batch
    which rows were removed."""

    def __init__(self, feed: Feed) -> None:
        super().__init__("events", assumes="k only grows, and a removed row is said")
        self.feed, self.reads, self.restores = feed, 0, []
        self.seen: set[int] = set()

    def read(self, since: Any) -> Batch | None:
        self.reads += 1
        new = self.feed.since(since)
        gone = self.seen - set(self.feed.rows)
        self.seen = set(self.feed.rows)
        cursor = max(new["k"].to_pylist(), default=since)
        if since is None:
            return Batch(table=new, cursor=cursor)
        lost = Feed(*gone).table(gone) if gone else None
        return Batch(table=new, deletes=lost, cursor=cursor, kind="changes")

    def restore(self, cursor: Any) -> Any:
        self.restores.append(cursor)
        table = self.feed.table(x for x in self.feed.rows if x <= cursor)
        self.seen = set(table["k"].to_pylist())
        return table


def query(feed: Feed) -> Source:
    return from_query(feed.since, cursor_on="k", name="events")


def keep(e: Any) -> Any:
    return e.select("k", "v")


def groups(e: Any) -> Any:
    return e.group_by("g").aggregate(s=e.v.sum(), n=e.count())


@sv.transform(requires={"events": [sv.arrives_within("ts", timedelta(hours=3))]})
def hourly(events: Any) -> Any:
    return events.group_by(events.ts.truncate("h").name("hour")).aggregate(n=events.count())


class Job:
    """`ahead` and `node` over one source. `node` is one read further than
    `ahead`, so after a restart that refreshes `ahead` first, the source stands
    at another read than `node` recorded."""

    def __init__(
        self, tmp: Path, node: Any, *ks: int, source: Any = query, engine: str = "duckdb"
    ) -> None:
        self.tmp, self.node, self.make, self.engine = tmp, node, source, engine
        self.feed = Feed(*ks)
        self.start()
        self.refresh("ahead")
        self.refresh("node")

    def start(self) -> None:
        self.source = self.make(self.feed)
        self.nodes = {
            "ahead": self.source.pipe(keep).write(DeltaSink(str(self.tmp / "ahead"))),
            "node": self.source.pipe(self.node).write(DeltaSink(str(self.tmp / "node"))),
        }

    def refresh(self, name: str = "node", **kw: Any) -> str:
        return str(self.nodes[name].refresh(engine=self.engine, **kw).nodes[0].started)

    def apart(self, *more: int) -> None:
        """`node` reads `more` rows, which `ahead` doesn't."""
        self.feed.add(*more)
        self.refresh()

    def rows(self, name: str = "node") -> list[tuple[Any, ...]]:
        return held(self.tmp / name)

    def version(self) -> int:
        return DeltaTable(str(self.tmp / "node")).version()


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("node", [keep, groups], ids=lambda f: f.__name__)
def test_it_goes_on_from_its_record(tmp_path: Path, engine: str, node: Any) -> None:
    job = Job(tmp_path, node, *range(1, 11), engine=engine)
    job.apart(11)
    job.feed.add(12)
    job.start()
    assert job.refresh("ahead").startswith("resumed")
    assert job.refresh().endswith(CAUGHT)
    want = Counter(k // 5 for k in range(1, 13))
    total = {g: sum(k for k in range(1, 13) if k // 5 == g) for g in want}
    assert job.rows() == (
        [(k, k) for k in range(1, 13)]
        if node is keep
        else sorted((g, total[g], n) for g, n in want.items())
    )
    # And from then on it reads the job's source.
    job.feed.add(13)
    assert job.refresh("ahead") == job.refresh() == "None"
    assert sum(r[-1] if node is groups else 1 for r in job.rows()) == 13


def averages(e: Any) -> Any:
    return e.group_by("g").aggregate(m=(e.v / 7.0).mean(), hi=e.v.max())


@pytest.mark.parametrize("engine", PROFILED)
def test_a_mean_in_other_last_digits_goes_on(tmp_path: Path, engine: str) -> None:
    """An engine adds the doubles in an order of its own (#5564)."""
    job = Job(tmp_path, averages, *range(1, 11), engine=engine)
    job.apart(11)
    stored: Any = SimpleNamespace(path=tmp_path / "node")
    moved(stored, 0)
    job.feed.add(12)
    job.start()
    assert job.refresh("ahead").startswith("resumed")
    assert job.refresh().endswith(CAUGHT)
    assert [(g, hi) for g, _m, hi in job.rows()] == [(0, 4), (1, 9), (2, 12)]
    assert job.rows()[2][1] == pytest.approx(11 / 7)


def test_a_projection_keeps_what_the_source_dropped(tmp_path: Path) -> None:
    job = Job(tmp_path, keep, *range(1, 11))
    job.apart(11)
    job.feed.drop(1, 2, 3)
    job.feed.add(12)
    job.start()
    job.refresh("ahead")
    assert job.refresh().endswith(CAUGHT)
    assert job.rows() == [(k, k) for k in range(1, 13)]


def test_a_row_that_leaves_between_the_two_reads_is_not_written_twice(tmp_path: Path) -> None:
    """The job has read rows 1 to 3 and the node's copy of the source no longer
    gives them, so the difference has them as new."""
    job = Job(tmp_path, keep, *range(1, 11))
    job.apart(11)
    job.feed.add(12)
    job.start()
    job.refresh("ahead")
    job.feed.drop(1, 2, 3)
    before = job.rows(), job.version()
    with pytest.raises(SinkKept):
        job.refresh()
    assert (job.rows(), job.version()) == before


def test_a_group_no_new_row_touches_may_have_lost_its_rows(tmp_path: Path) -> None:
    job = Job(tmp_path, groups, *range(1, 11))
    job.apart(11)
    job.feed.drop(1, 2, 3)  # of group 0
    job.feed.add(12)
    job.start()
    job.refresh("ahead")
    assert job.refresh().endswith(CAUGHT)
    assert job.rows() == [(0, 10, 4), (1, 35, 5), (2, 33, 3)]


def test_a_group_a_new_row_touches_may_not(tmp_path: Path) -> None:
    job = Job(tmp_path, groups, *range(1, 11))
    job.apart(11)
    job.feed.drop(10)  # of group 2, as 12 is
    job.feed.add(12)
    job.start()
    job.refresh("ahead")
    before = job.rows()
    with pytest.raises(SinkKept):
        job.refresh()
    assert job.rows() == before


def test_final_buckets_of_a_node_that_lags(tmp_path: Path) -> None:
    """At each of several restarts, as if it had a source object of its own."""
    job = Job(tmp_path, hourly, *range(1, 9))
    for k in (12, 20, 28):
        job.apart(k)
        job.feed.add(k + 2)
        job.start()
        job.refresh("ahead")
        assert job.refresh().endswith(CAUGHT)
    ks = [*range(1, 9), 12, 14, 20, 22, 28, 30]
    want = Counter(DAY + timedelta(hours=k // 2) for k in ks)
    assert job.rows() == sorted(want.items())


def test_a_late_row_may_have_left_the_source(tmp_path: Path) -> None:
    """#6494: to the node's record, rows 1 to 7 look new, since the source dropped them after
    the job read them. The message says so, and a restarted job goes on."""
    job = Job(tmp_path, hourly, *range(1, 11))
    job.apart(11, 20)
    job.feed.add(21)
    job.start()
    job.refresh("ahead")
    job.feed.drop(*range(1, 8))
    before = job.rows(), job.version()
    with pytest.raises(PreconditionError, match="7 inserted.*Restart the job") as raised:
        job.refresh()
    assert raised.value.rows is not None and raised.value.source == "events"
    assert (job.rows(), job.version()) == before
    job.start()
    job.refresh("ahead")
    job.refresh()
    ks = [*range(1, 12), 20, 21]
    assert job.rows() == sorted(Counter(DAY + timedelta(hours=k // 2) for k in ks).items())


def test_a_row_changed_between_the_two_reads(tmp_path: Path) -> None:
    """A source that only adds rows gives another table at the recorded cursor
    than the one the job read: not two states of one table."""
    job = Job(tmp_path, groups, *range(1, 11))
    job.apart(11)
    job.feed.add(12)
    job.start()
    job.refresh("ahead")
    job.feed.rows[10] = 1000
    before = job.rows()
    with pytest.raises(SinkKept):
        job.refresh()
    assert job.rows() == before


def test_a_job_that_reads_page_by_page(tmp_path: Path) -> None:
    """Its read may not have got to the node's cursor yet. The node ends with
    every row once, after the job has read on."""

    class Paged(Counted):
        def read(self, since: Any) -> Batch:
            page = self.feed.since(since).slice(0, 4)
            return Batch(table=page, cursor=max(page["k"].to_pylist(), default=since))

    job = Job(tmp_path, keep, *range(1, 5), source=Paged)
    for more in (range(5, 9), range(9, 13)):
        job.apart(*more)
    job.start()
    job.refresh("ahead")  # to 8, where the node has read to 12
    for _ in range(3):
        job.refresh()
        assert set(job.rows()) <= {(k, k) for k in range(1, 13)}
        assert len(job.rows()) == len(set(job.rows()))
        job.refresh("ahead")
    job.refresh()
    assert job.rows() == [(k, k) for k in range(1, 13)]


def test_a_row_that_was_really_removed(tmp_path: Path) -> None:
    """A source of the user's own that says so: the difference has it too."""
    job = Job(tmp_path, groups, *range(1, 11), source=Counted)
    job.apart(11)
    job.feed.add(12)
    job.start()
    job.refresh("ahead")
    job.feed.drop(7)
    job.refresh("ahead")
    job.feed.add(7)  # as the source gives its table at the record
    assert job.refresh().endswith(CAUGHT)
    assert job.rows() == [(0, 10, 4), (1, 28, 4), (2, 33, 3)]


def test_the_source_is_read_once_and_restored_once_for_each_cursor(tmp_path: Path) -> None:
    job = Job(tmp_path, groups, *range(1, 11), source=Counted)
    job.apart(11)
    job.feed.add(12)
    job.start()
    before = job.source.reads  # one, for the schema that the source doesn't declare
    sv.group(*job.nodes.values()).refresh(engine="duckdb")
    assert job.source.reads == before + 1
    assert sorted(job.source.restores) == [10, 11]


@sv.transform(requires={"events": [ibis._.v < 100]})
def bounded(events: Any) -> Any:
    return events.select("k", "v")


ERRORS = {"row": None, "check": CheckFired("overflow in SUM"), "disk": OSError("no space left")}


@pytest.mark.parametrize("kind", ERRORS)
def test_an_error_about_the_new_data_has_no_advice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """A source of its own for the node, as the advice says, has the same row."""
    job = Job(tmp_path, bounded, *range(1, 11))
    job.apart(11)
    before = job.rows()
    job.feed.rows[12] = 500 if kind == "row" else 12
    job.start()
    job.refresh("ahead")

    def fails(*_a: Any) -> Any:
        raise ERRORS[kind] or AssertionError

    if kind != "row":
        monkeypatch.setattr(stages._Stage, "refresh", fails)
    error: BaseException | None = None
    try:  # a check that fired holds the node, and the others are raised
        error = job.nodes["node"].refresh().nodes[0].held_error
    except (PreconditionError, OSError) as e:
        error = e
    want = {"row": PreconditionError, "check": CheckFired, "disk": OSError}[kind]
    assert isinstance(error, want)
    errors: list[BaseException] = []
    while error is not None:
        errors.append(error)
        error = error.__cause__ or error.__context__
    notes = [n for x in errors for n in getattr(x, "__notes__", ())]
    assert any("A source object of its own" in n for n in notes) == (kind == "disk")
    assert job.rows() == before
    monkeypatch.undo()
    job.feed.rows[12] = 12
    job.start()
    job.refresh("ahead")
    assert job.refresh().endswith(CAUGHT)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("node", [keep, groups, lambda e: e.aggregate(n=e.count())])
def test_a_row_that_was_away_for_the_jobs_read(tmp_path: Path, engine: str, node: Any) -> None:
    """The source has the row again when the node's record is compared, so the two
    agree, and the job's read hasn't: computed from it, the node lost the row (#5605)."""
    job = Job(tmp_path, node, *range(1, 11), engine=engine)
    job.apart(11)
    before = job.rows()
    job.start()
    job.feed.drop(3)
    job.feed.add(12)
    job.refresh("ahead")
    job.feed.add(3)
    with pytest.raises(SinkKept, match=r"has 1 row\(s\) that its latest read lacks") as e:
        job.refresh()
    assert "Run the job again" in str(e.value)
    assert job.rows() == before
    job.start()
    job.refresh("ahead")
    job.refresh()
    alone = tmp_path / "alone"
    query(job.feed).pipe(node).write(DeltaSink(str(alone))).refresh(engine=engine)
    assert job.rows() == held(alone)


def test_nothing_new_writes_nothing(tmp_path: Path) -> None:
    job = Job(tmp_path, keep, *range(1, 11))
    job.apart(11)
    job.start()
    job.refresh("ahead")
    version = job.version()
    job.refresh()
    assert job.version() == version
    assert job.rows() == [(k, k) for k in range(1, 12)]


def test_an_audit_compares_at_the_record(tmp_path: Path) -> None:
    job = Job(tmp_path, groups, *range(1, 11))
    job.apart(11)
    job.feed.add(12)
    job.start()
    job.refresh("ahead")
    assert CAUGHT in job.refresh(audit=True)
    job.apart(13)
    job.start()
    job.feed.add(14)
    job.refresh("ahead")
    job.feed.rows[1] = 100  # nothing touches its group
    with pytest.raises(AuditError):
        job.refresh(audit=True)


def test_a_join_of_which_one_source_is_apart(tmp_path: Path) -> None:
    feed, names = Feed(*range(1, 11)), Feed(0, 1, 2, 3)

    @sv.transform()
    def joined(events: Any, names: Any) -> Any:
        return events.join(names.select(g="k", w="v"), "g").select("k", "w")

    def start() -> list[Any]:
        events = query(feed)
        named = from_query(names.since, cursor_on="k", name="names")
        ahead = events.pipe(keep).write(DeltaSink(str(tmp_path / "ahead")))
        return [ahead, joined(events, named).write(DeltaSink(str(tmp_path / "node")))]

    ahead, node = start()
    ahead.refresh()
    node.refresh()
    feed.add(11)
    node.refresh()
    feed.add(12, 16)
    ahead, node = start()
    ahead.refresh()
    assert str(node.refresh().nodes[0].started).endswith(CAUGHT)
    assert held(tmp_path / "node") == [(k, k // 5) for k in (*range(1, 13), 16)]


def test_a_changed_query_is_compared_at_the_record(tmp_path: Path) -> None:
    """The new rows stop nothing, and a stored row that the change leaves out
    does: sverify can't tell it from one that the source lost (ruling 573)."""
    job = Job(tmp_path, keep, *range(1, 11))
    job.apart(11)
    job.feed.add(12)
    job.node = lambda e: e.filter(e.k > 2).select("k", "v")
    job.start()
    job.refresh("ahead")
    with pytest.raises(SinkKept, match=r"holds 2 row\(s\) .*another read.*the plan changed"):
        job.refresh()
    assert job.rows() == [(k, k) for k in range(1, 12)]
    job.node = lambda e: e.filter(e.k > 0).select("k", "v")
    job.start()
    job.refresh("ahead")
    assert "the plan changed" in job.refresh()
    assert job.rows() == [(k, k) for k in range(1, 13)]


def test_sink_kept_has_its_own_code_and_a_public_home():
    """`SinkKept` is importable from `sverify.errors`, as the other errors a
    refresh raises are, and has a code of its own (#5979)."""
    import sverify.errors as errors
    from sverify._retention import SinkKept as defined

    assert errors.SinkKept is defined
    assert "SinkKept" in errors.__all__
    assert defined.code == "sink_kept"
    assert issubclass(defined, errors.SverifyError)
