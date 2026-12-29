"""A source table with an `arrives_within` is dropped and created again under a
running job (#5917, ruling 649): the new table's watermark starts from its own
rows, and the job ends as a restarted one does. A sink that has final buckets of
the old table keeps them, and the refresh stops."""

from __future__ import annotations

import contextlib
import shutil
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS
from spark_session import needs_jvm
from sverify.errors import ConcurrentWriteError, PreconditionError, SverifyError
from sverify.io import Batch, DeltaSink, DeltaSource, IcebergSink, IcebergSource, Sink, Source
from sverify.nodes import SinkKept

pytest.importorskip("deltalake")
sql = pytest.importorskip("pyiceberg.catalog.sql")
from deltalake import DeltaTable, write_deltalake  # noqa: E402
from pyiceberg.types import LongType  # noqa: E402

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

T0 = datetime(2026, 11, 3)
SCHEMA = pa.schema([("ts", pa.timestamp("us")), ("cpu", pa.int64())])
FEED = {"delta.enableChangeDataFeed": "true"}


def at(hour: float) -> datetime:
    return T0 + timedelta(hours=hour)


def samples(*hours: float) -> pa.Table:
    return pa.table({"ts": [at(h) for h in hours], "cpu": [1] * len(hours)}, schema=SCHEMA)


class Lake:
    """Tables of one format under `root`, and jobs from `samples` to `out`."""

    def __init__(self, root: Any, source: str, sink: str, engine: str) -> None:
        root.mkdir(exist_ok=True)
        self.root, self.source, self.sink, self.engine = root, source, sink, engine
        self.catalog = sql.SqlCatalog("c", uri=f"sqlite:///{root}/c.db", warehouse=f"file://{root}")
        self.catalog.create_namespace("db")

    def create(self, *hours: float, name: str = "samples") -> None:
        """The table with rows at `hours`; one that is there is dropped first."""
        rows = samples(*hours)
        if self.source == "delta":
            shutil.rmtree(self.root / name, ignore_errors=True)
            write_deltalake(str(self.root / name), rows, configuration=FEED)
            return
        if self.catalog.table_exists(f"db.{name}"):
            self.catalog.drop_table(f"db.{name}")
        self.catalog.create_table(f"db.{name}", schema=rows.schema).append(rows)

    def arrive(self, *hours: float, name: str = "samples") -> None:
        if self.source == "delta":
            write_deltalake(str(self.root / name), samples(*hours), mode="append")
        else:
            self.catalog.load_table(f"db.{name}").append(samples(*hours))

    def read(self, name: str = "samples") -> Any:
        if self.source == "delta":
            return DeltaSource(str(self.root / name), name=name)
        return IcebergSource(self.catalog, f"db.{name}", name=name)

    def into(self, name: str) -> Any:
        if self.sink == "delta":
            return DeltaSink(str(self.root / name))
        return IcebergSink(self.catalog, f"db.{name}")

    def job(self, out: str = "out") -> Callable[..., Any]:
        node = hourly(self.read()).write(self.into(out))
        return lambda **kw: node.refresh(engine=self.engine, **kw)

    def rows(self, out: str = "out") -> dict[int, int]:
        table = (
            DeltaTable(str(self.root / out)).to_pyarrow_table()
            if self.sink == "delta"
            else self.catalog.load_table(f"db.{out}").scan().to_arrow()
        ).to_pylist()
        assert len({r["hour"] for r in table}) == len(table)
        return {int((r["hour"] - T0) / timedelta(hours=1)): r["n"] for r in table}

    def record(self, out: str = "out") -> Any:
        return self.into(out).source().contract()


late = sv.arrives_within("ts", timedelta(hours=1))


@sv.transform(requires={"samples": [late]})
def hourly(samples: Any) -> Any:
    return samples.group_by(hour=samples.ts.truncate("h")).aggregate(n=samples.count())


both = pytest.mark.parametrize("engine", DUCKDB_POLARS)
sources = pytest.mark.parametrize("source", ["delta", "iceberg"])
sinks = pytest.mark.parametrize("sink", ["delta", "iceberg"])
how = pytest.mark.parametrize("restart", [False, True], ids=["running", "restarted"])


@both
@sources
@how
@pytest.mark.parametrize(
    "new",
    [(14,), (2, 2.5), (1, 20), (), (1, 10, 10.5, 13)],
    ids=["none final", "before the watermark", "one final", "no rows", "the same rows"],
)
def test_final_buckets_of_the_old_table_stay(tmp_path, source, engine, restart, new) -> None:
    """The record decides, whatever the new table makes final."""
    lake = Lake(tmp_path, source, "delta", engine)
    lake.create(1, 10, 10.5)
    job = lake.job()
    job()
    lake.arrive(13)
    job()
    rows, record = lake.rows(), lake.record()
    assert rows == {1: 1, 10: 2, 13: 1}
    assert record.retention["final_through"] == at(11).isoformat()
    lake.create(*new)
    job = lake.job() if restart else job
    for _again in range(2):
        with pytest.raises(SinkKept, match="holds final buckets of hour"):
            job()
        assert (lake.rows(), lake.record()) == (rows, record)
    # The way on that the message names.
    lake.job("fresh")()
    assert sum(lake.rows("fresh").values()) == len(new)


def _open_only(lake: Lake) -> Callable[..., Any]:
    """A job over a sink that lets go of the old table's rows."""
    lake.create(10, 10.5)
    job = lake.job()
    job()
    if lake.sink == "iceberg":  # it holds every bucket in its state
        lake.arrive(13)
        job()
    return job


@both
@sources
@sinks
@how
@pytest.mark.parametrize(
    "new, audit",
    [((2, 2.5), False), ((2, 2.5, 8), True), ((2, 14), False)],
    ids=["none final", "one final, audit", "after it too"],
)
def test_rows_before_the_old_watermark_are_not_late(
    tmp_path, source, sink, engine, restart, new, audit
) -> None:
    lake = Lake(tmp_path, source, sink, engine)
    job = _open_only(lake)
    lake.create(*new)
    job = lake.job() if restart else job
    out = job(audit=audit)
    if not restart:
        text = str(out)
        assert "created again" in text
        assert "its watermark starts from the new table" in text
    first = lake.job("first")  # a job that never saw the old table
    first()
    assert lake.rows() == lake.rows("first")
    assert lake.record().retention == lake.record("first").retention

    # From here on the new table's watermark holds, for both jobs alike.
    lake.arrive(max(new) + 0.5)
    job(audit=audit)
    first()
    assert lake.rows() == lake.rows("first")
    assert lake.record().retention == lake.record("first").retention
    before = lake.rows()
    lake.arrive(min(new) - 1.75)
    for refresh in (job, first):
        with pytest.raises(PreconditionError, match="before the watermark"):
            refresh()
    assert lake.rows() == before


@both
@sources
@pytest.mark.parametrize("change", ["overwritten", "restored"])
def test_the_same_table_keeps_its_watermark(tmp_path, source, engine, change) -> None:
    lake = Lake(tmp_path, source, "iceberg", engine)
    lake.create(2)
    lake.arrive(10, 10.5)
    at_delta = str(lake.root / "samples")
    first = f"ts < '{at(3).isoformat()}'"

    def table() -> Any:
        return DeltaTable(at_delta) if source == "delta" else lake.catalog.load_table("db.samples")

    whole = 1 if source == "delta" else table().current_snapshot().snapshot_id
    table().delete(first.replace("T", " ") if source == "delta" else first)
    job = lake.job()
    job()
    rows = lake.rows()
    assert rows == {10: 2}
    if change == "overwritten" and source == "delta":
        write_deltalake(at_delta, samples(2), mode="overwrite")
    elif change == "overwritten":
        table().overwrite(samples(2))
    elif source == "delta":
        table().restore(whole)
    else:
        table().manage_snapshots().set_current_snapshot(whole).commit()
    with pytest.raises(PreconditionError, match="before the watermark"):
        job()
    assert lake.rows() == rows


@both
@how
def test_a_column_name_that_stands_for_another_field(tmp_path, engine, restart) -> None:
    """The same Iceberg table, set aside after a restart (#5732): the running job
    follows it."""
    lake = Lake(tmp_path, "iceberg", "iceberg", engine)
    lake.create(10, 10.5)
    job = lake.job()
    job()
    for change in ("delete", "add"):
        with lake.catalog.load_table("db.samples").update_schema(True) as update:
            if change == "delete":
                update.delete_column("cpu")
            else:
                update.add_column("cpu", LongType())
    lake.arrive(2)
    (lake.job() if restart else job)()
    assert lake.rows() == {2: 1, 10: 2}


@both
@sources
def test_each_node_and_each_table_has_its_own(tmp_path, source, engine) -> None:
    """Two nodes of one job read the table created again, and one of them also
    a table that stays, whose watermark stays too."""
    lake = Lake(tmp_path, source, "iceberg", engine)
    lake.create(10, 10.5)
    lake.create(10, 10.75, name="other")
    bound = sv.arrives_within("ts", timedelta(hours=1))

    @sv.transform(requires={"samples": [bound], "other": [bound]})
    def union(samples: Any, other: Any) -> Any:
        t = samples.union(other)
        return t.group_by(hour=t.ts.truncate("h")).aggregate(n=t.count())

    one = hourly(lake.read()).write(lake.into("one"))
    two = union(lake.read(), lake.read("other")).write(lake.into("two"))
    nodes = sv.group(one, two)
    nodes.refresh(engine=engine)
    lake.create(2)
    nodes.refresh(engine=engine)
    assert lake.rows("one") == {2: 1}
    assert lake.rows("two") == {2: 1, 10: 2}
    lake.arrive(1.5)
    nodes.refresh(engine=engine)
    assert lake.rows("two") == {1: 1, 2: 1, 10: 2}
    lake.arrive(2, name="other")
    with pytest.raises(PreconditionError, match="before the watermark"):
        nodes.refresh(engine=engine)
    assert lake.rows("two") == {1: 1, 2: 1, 10: 2}


class Purged(Source):
    """Rows of `samples` with a growing time, of which old ones are purged."""

    def __init__(self, hours: list[float]) -> None:
        super().__init__("events", assumes="ts only grows")
        self.hours = hours

    def read(self, since: Any) -> Batch | None:
        new = [h for h in self.hours if since is None or h > since]
        return Batch(table=samples(*new), cursor=max(new, default=since))

    def restore(self, cursor: Any) -> Any:
        return samples(*(h for h in self.hours if h <= cursor))


@both
@pytest.mark.parametrize("source", ["delta", "delta, old files kept", "iceberg"])
@sinks
@pytest.mark.parametrize("purged", ["before", "after"])
@pytest.mark.parametrize("new", [(2,), (10, 11)], ids=["before the watermark", "after it"])
def test_beside_a_source_that_forgets(tmp_path, source, sink, engine, purged, new) -> None:
    """`purged` before the running job starts, or after it read the rows. A running job
    that holds the purged rows loses none and writes (F634, R4). A restarted one knows only
    the record, and stops (F573, Q1). So does one that resumed and holds the Delta table as
    its files, once they are gone: it starts again from the sink."""

    def end(root: Any, restart: bool) -> tuple[str, dict[int, int]]:
        lake = Lake(root, source.split(",")[0], sink, engine)
        lake.create(10, 10.5)
        hours: list[float] = [3, 4, 9]

        @sv.transform(requires={"samples": [late]})
        def union(samples: Any, events: Any) -> Any:
            t = samples.union(events)
            return t.group_by(hour=t.ts.truncate("h")).aggregate(n=t.count())

        def start() -> Any:
            node = union(lake.read(), Purged(hours)).write(lake.into("out"))
            return lambda: node.refresh(engine=engine)

        start()()
        if purged == "before":
            hours[:] = [9]
        job = start()
        job()
        hours[:] = [9]
        files = {f: f.read_bytes() for f in (root / "samples").glob("*.parquet")}
        lake.create(*new)
        if "kept" in source:
            for file, content in files.items():
                file.write_bytes(content)
        try:
            (start() if restart else job)()
        except SverifyError as e:
            return type(e).__name__, dict(sorted(lake.rows().items()))
        return "ran", dict(sorted(lake.rows().items()))

    running, restarted = end(tmp_path / "a", False), end(tmp_path / "b", True)
    held = {3: 1, 4: 1, 9: 1, 10: 2}
    assert restarted == ("SinkKept", held)
    if source != "delta" and purged == "after":
        # Every row of `events` that the job read, the purged ones at 3 and 4 too.
        assert running == ("ran", {3: 1, 4: 1, 9: 1} | dict.fromkeys(new, 1))
    else:
        assert running == ("SinkKept", held)


@both
@sources
@how
def test_a_join_with_the_table_created_again_keeps_the_watermark(
    tmp_path, source, engine, restart
) -> None:
    """The times are of the other table. A join drops no bucket, so its sink is replaced."""
    lake = Lake(tmp_path, source, "delta", engine)
    lake.create(1, 10, 10.5, 13)
    lake.create(1, 10, 10.5, 13, name="known")

    @sv.transform(requires={"samples": [late]})
    def seen(samples: Any, known: Any) -> Any:
        t = samples.semi_join(known, "ts")
        return t.group_by(hour=t.ts.truncate("h")).aggregate(n=t.count())

    def start() -> Any:
        return seen(lake.read(), lake.read("known")).write(lake.into("out"))

    node = start()
    node.refresh(engine=engine)
    lake.create(1, 13, name="known")
    lake.arrive(13.5)
    node = start() if restart else node
    node.refresh(engine=engine)
    assert lake.rows() == {1: 1, 13: 1}
    lake.arrive(2)
    with pytest.raises(PreconditionError, match="before the watermark"):
        node.refresh(engine=engine)


@both
@sources
@sinks
def test_a_commit_that_raises_puts_the_old_watermark_back(
    tmp_path, monkeypatch, source, sink, engine
) -> None:
    lake = Lake(tmp_path, source, sink, engine)
    job = _open_only(lake)
    lake.create(2, 2.5)
    from sverify.incremental import Pipeline

    commit, pipes = Pipeline._pin_digest, []

    def raises(self: Any, *args: Any) -> None:
        pipes.append((self, dict(self.latest), dict(self.table_ids)))
        raise OSError("no more memory")

    monkeypatch.setattr(Pipeline, "_pin_digest", raises)
    with pytest.raises(OSError, match="no more memory"):
        job()
    monkeypatch.setattr(Pipeline, "_pin_digest", commit)
    pipe, inside, _ids = pipes[0]
    assert list(inside.values()) == [at(2.5)]
    assert list(pipe.latest.values()) == [at(13 if sink == "iceberg" else 10.5)]
    job()
    assert lake.rows() == {2: 2}
    assert list(pipe.latest.values()) == [at(2.5)]


@both
@sources
@sinks
def test_a_write_that_lands_and_raises(tmp_path, monkeypatch, source, sink, engine) -> None:
    lake = Lake(tmp_path, source, sink, engine)
    job = _open_only(lake)
    lake.create(2, 2.5)
    kind = DeltaSink if sink == "delta" else IcebergSink
    write = kind.write

    def lands(self: Any, change: Any) -> Any:
        write(self, change)
        raise OSError("connection reset")

    monkeypatch.setattr(kind, "write", lands)
    with pytest.raises(OSError, match="connection reset"):
        job()
    monkeypatch.setattr(kind, "write", write)
    lake.arrive(3)
    job()
    assert lake.rows() == {2: 2, 3: 1}
    lake.job()()
    assert lake.rows() == {2: 2, 3: 1}


@both
@sources
@pytest.mark.parametrize("sink", ["delta", "delta with final buckets", "iceberg"])
@pytest.mark.parametrize("new", [(2, 2.5), (2, 2.5, 8)], ids=["none final", "one final"])
def test_two_jobs_in_turn(tmp_path, source, sink, engine, new) -> None:
    lake = Lake(tmp_path, source, sink.split()[0], engine)
    lake.create(10, 10.5)
    one, two = lake.job(), lake.job()
    one()
    two()
    if stops := "final" in sink:
        lake.arrive(13)
        one()
        two()
    want = before = lake.rows()
    lake.create(*new)
    for late_row in (max(new) + 0.4, None):
        for job in (one, two, one):
            if stops:
                with pytest.raises(SinkKept, match="holds final buckets"):
                    job()
            else:
                job()
                want = dict(Counter(int(h) for h in new))
            assert lake.rows() == want
        if late_row is not None:
            new = (*new, late_row)
            lake.arrive(late_row)
    assert not stops or lake.rows() == before


def _before_the_write(patch: pytest.MonkeyPatch, *steps: Callable[[], Any]) -> list[int]:
    """The next writes of a sink run one of `steps` each, once their refresh has read its
    sources. The steps' own writes run none. Returns the steps that ran."""
    commit, ran, busy = Sink._commit, [], []

    def first(self: Any) -> Any:
        if not busy and len(ran) < len(steps):
            busy.append(True)
            try:
                steps[len(ran)]()
            finally:
                busy.clear()
            ran.append(len(ran))
        return commit(self)

    patch.setattr(Sink, "_commit", first)
    return ran


def _rows_of(new: Any) -> dict[int, int]:
    return dict(Counter(int(h) for h in new))


@pytest.mark.parametrize("engine", [*DUCKDB_POLARS, "spark"])
@sources
@sinks
@pytest.mark.parametrize("new", [(2, 2.5), (14, 14.5)], ids=["before the watermark", "after it"])
@pytest.mark.parametrize("arrives", [10.75, 13], ids=["none final", "one final"])
def test_a_job_that_read_the_old_table_does_not_write_last(
    tmp_path, monkeypatch, source, sink, engine, new, arrives
) -> None:
    """#6550: the table is created again, and the other job reads and writes it, between this
    job's read and its write. Released 0.13.0 ended with the old table's rows, with rows of
    both, or with a sink that no job could write any more."""
    if engine == "spark":
        needs_jvm()
        if (source, sink) != ("delta", "delta"):
            pytest.skip("the commit is the same on every engine: one format is enough")
    lake = Lake(tmp_path, source, sink, engine)
    lake.create(10, 10.5)
    other, older = lake.job(), lake.job()
    other()
    older()
    lake.arrive(arrives)

    def created_again() -> None:
        lake.create(*new)
        # A running job may hold the old table as its files, which are gone.
        lake.job()()
        assert lake.rows() == _rows_of(new)

    stops = []
    commit = Sink._commit

    def watched(self: Any) -> Any:
        before = lake.rows(), lake.record()
        try:
            return commit(self)
        except ConcurrentWriteError as e:
            stops.append(str(e))
            assert (lake.rows(), lake.record()) == before
            assert self._written is None and self._pending is None
            raise

    monkeypatch.setattr(Sink, "_commit", watched)
    _before_the_write(monkeypatch, created_again)
    older()  # stops, and tries once more by itself (F567)
    assert len(stops) == 1 and "samples" in stops[0] and "Nothing was written" in stops[0]
    assert lake.rows() == _rows_of(new)
    lake.arrive(new[1] + 0.25)
    for job in (other, older, lake.job(), older):
        job()
        assert lake.rows() == _rows_of((*new, new[1] + 0.25))


@both
@sources
@sinks
def test_a_table_created_again_twice(tmp_path, monkeypatch, source, sink, engine) -> None:
    """Between this job's check of the id and its commit, the table is created again and the
    other job writes: the commit is refused, since the sink's record is another by then."""
    lake = Lake(tmp_path, source, sink, engine)
    lake.create(10, 10.5)
    older = lake.job()
    older()
    lake.create(2, 2.5)
    write, raced = type(lake.into("out")).write, []

    def races(self: Any, change: Any) -> Any:
        if not raced:
            raced.append(True)
            lake.create(3)
            lake.job()()
            assert lake.rows() == {3: 1}
        return write(self, change)

    monkeypatch.setattr(type(lake.into("out")), "write", races)
    older()
    assert raced and lake.rows() == {3: 1}
    # Each of the refresh's two tries meets a table created again: it says so.
    steps = [lambda n=n: (lake.create(n), lake.job()()) for n in (4, 5)]
    lake.create(1)
    ran = _before_the_write(monkeypatch, *steps)
    with pytest.raises(ConcurrentWriteError, match="Nothing was written"):
        older()
    assert ran == [0, 1] and lake.rows() == {5: 1}
    older()
    assert lake.rows() == {5: 1}


@both
@sources
@sinks
def test_one_of_two_tables_created_again(tmp_path, monkeypatch, source, sink, engine) -> None:
    lake = Lake(tmp_path, source, sink, engine)
    lake.create(10, 10.5)
    lake.create(10, 10.75, name="known")
    bound = sv.arrives_within("ts", timedelta(hours=1))

    @sv.transform(requires={"samples": [bound], "known": [bound]})
    def union(samples: Any, known: Any) -> Any:
        t = samples.union(known)
        return t.group_by(hour=t.ts.truncate("h")).aggregate(n=t.count())

    def start() -> Callable[[], Any]:
        node = union(lake.read(), lake.read("known")).write(lake.into("out"))
        return lambda: node.refresh(engine=engine)

    older = start()
    older()
    lake.arrive(10.6, name="known")

    def created_again() -> None:
        lake.create(2)
        start()()
        assert lake.rows() == {2: 1, 10: 3}

    _before_the_write(monkeypatch, created_again)
    older()
    assert lake.rows() == {2: 1, 10: 3}


@both
@sinks
def test_a_column_name_that_moves_before_the_write(tmp_path, monkeypatch, sink, engine) -> None:
    lake = Lake(tmp_path, "iceberg", sink, engine)
    lake.create(10, 10.5)
    older = lake.job()
    older()
    lake.arrive(10.75)

    def moved() -> None:
        for change in ("delete", "add"):
            with lake.catalog.load_table("db.samples").update_schema(True) as update:
                if change == "delete":
                    update.delete_column("cpu")
                else:
                    update.add_column("cpu", LongType())
        lake.arrive(11)
        lake.job()()

    _before_the_write(monkeypatch, moved)
    older()
    assert lake.rows() == {10: 3, 11: 1}


@both
@sources
@sinks
def test_an_id_that_cannot_be_read_stops_the_write(
    tmp_path, monkeypatch, source, sink, engine
) -> None:
    lake = Lake(tmp_path, source, sink, engine)
    lake.create(10, 10.5)
    job = lake.job()
    job()
    lake.create(2)
    before, reader = (lake.rows(), lake.record()), type(lake.read())
    commit = Sink._commit

    def unread(self: Any, version: Any) -> Any:
        raise OSError("storage is away")

    def away(self: Any) -> Any:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(reader, "_id_at", unread)
            return commit(self)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Sink, "_commit", away)
        with pytest.raises(OSError, match="storage is away"):
            job()
    assert (lake.rows(), lake.record()) == before
    job()
    assert lake.rows() == {2: 1}


@both
@sources
def test_an_older_job_that_dropped_buckets_stops(tmp_path, source, engine) -> None:
    """Its view lacks their rows, and the sink has the new table's, in a record that names
    no final bucket: the sink was dropped, or no other job could have written it."""
    lake = Lake(tmp_path, source, "delta", engine)
    lake.create(10, 10.5)
    older = lake.job()
    older()
    lake.arrive(13)
    older()
    lake.arrive(13.5)
    commit, raced = Sink._commit, []

    def races(self: Any) -> Any:
        if not raced:
            raced.append(self._view.retired_rows)
            shutil.rmtree(lake.root / "out")
            lake.create(2, 2.5)
            lake.job()()
        return commit(self)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Sink, "_commit", races)
        with contextlib.suppress(ConcurrentWriteError):
            older()
    assert raced == [1]
    assert lake.rows() == {2: 2}
