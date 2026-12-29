"""Two running jobs that write one sink with final buckets, over a table whose
rows expire (#5864): neither deletes nor passes on what the other one stored."""

from __future__ import annotations

import shutil
import warnings
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import ConcurrentWriteError, PreconditionError, SverifyWarning
from sverify.io import DeltaSink, DeltaSource, IcebergSink
from sverify.nodes import SinkKept, _Stage

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

T0 = datetime(2026, 11, 3)
SCHEMA = pa.schema([("ts", pa.timestamp("us")), ("cpu", pa.int64())])


def count(t: Any) -> Any:
    return t.count()


def peak(t: Any) -> Any:
    return t.cpu.max()


class Lake:
    """`samples`, its hourly sink, and jobs over the two."""

    def __init__(self, root: Any, engine: str = "duckdb") -> None:
        self.samples, self.out, self.engine = f"{root}/samples", f"{root}/out", engine
        write_deltalake(
            self.samples,
            self._rows([(1, 1), (10, 3), (10.5, 4)]),
            configuration={"delta.enableChangeDataFeed": "true"},
        )

    @staticmethod
    def _rows(rows: list[tuple[float, int]]) -> pa.Table:
        return pa.table(
            {"ts": [T0 + timedelta(hours=h) for h, _c in rows], "cpu": [c for _h, c in rows]},
            schema=SCHEMA,
        )

    def job(
        self, value: Callable[[Any], Any] = count, source: Any = DeltaSource, **kw: Any
    ) -> Callable[[], Any]:
        times = [_.ts >= datetime(2000, 1, 1), _.ts < datetime(2100, 1, 1)]
        late = sv.arrives_within("ts", timedelta(hours=1))
        requires = {"samples": [late, *times, *kw.pop("requires", [])]}

        @sv.transform(requires=requires, **kw)
        def hourly(samples: Any) -> Any:
            return samples.group_by(hour=samples.ts.truncate("h")).aggregate(n=value(samples))

        node = hourly(source(self.samples, name="samples")).write(self.sink())
        return lambda: node.refresh(engine=self.engine)

    def sink(self) -> Any:
        return DeltaSink(self.out)

    def meddle(self) -> None:
        """Another program's change of a final bucket."""
        DeltaTable(self.out).update({"n": "99"}, predicate=f"hour = '{T0 + timedelta(hours=1)}'")

    def add_foreign(self) -> None:
        """Another program's row in the sink."""
        rows = self.stored()
        one = {f.name: None for f in rows.schema} | {"hour": T0, "n": 99}
        self.append(pa.Table.from_pylist([one], schema=rows.schema))

    def append(self, rows: pa.Table) -> None:
        write_deltalake(self.out, rows, mode="append")

    def drop(self) -> None:
        shutil.rmtree(self.out)

    def stored(self) -> pa.Table:
        return DeltaTable(self.out).to_pyarrow_table()

    def arrive(self, hour: float) -> None:
        write_deltalake(self.samples, self._rows([(hour, 1)]), mode="append")

    def expire(self) -> None:
        """Drop the rows of hour 10."""
        late = T0 + timedelta(hours=11)
        DeltaTable(self.samples).delete(f"ts < '{late}' and ts > '{T0 + timedelta(hours=2)}'")

    def rows(self) -> dict[int, int]:
        rows = self.stored().to_pylist()
        assert len({r["hour"] for r in rows}) == len(rows)
        return {r["hour"].hour: r["n"] for r in rows}


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("seen", [True, False])
@pytest.mark.parametrize("earlier", [True, False])
def test_a_bucket_that_the_other_job_made_final_stays(tmp_path, engine, seen, earlier) -> None:
    """`seen`: the other job read the expiry too. `earlier`: this one has
    final buckets of its own."""
    lake = Lake(tmp_path, engine)
    slow, fast = lake.job(), lake.job()
    if earlier:
        lake.arrive(10.75)
    slow()
    lake.arrive(13)
    fast()
    before = lake.rows()
    lake.expire()
    if seen:
        fast()
    lake.arrive(14)
    assert "started over, as another job wrote its sink" in str(slow())
    assert lake.rows() == before | {14: 1}
    # The record still says that the sink has the only copy of hour 10.
    with pytest.raises(SinkKept, match="expired"):
        lake.job(peak)()
    fast()
    assert lake.rows() == before | {14: 1}


class Behind(DeltaSource):
    """A job that read the table before its last commit, and writes later."""

    def latest(self) -> int:
        return super().latest() - 1


@pytest.mark.parametrize("commits", [1, 2])
def test_a_commit_during_the_refresh_is_not_written_over(tmp_path, monkeypatch, commits) -> None:
    """The refresh starts over from the sink and tries once more (#5867). It
    stops if the other job commits during that try too."""
    lake = Lake(tmp_path)
    slow, fast = lake.job(), lake.job(source=Behind)
    slow()
    commit, raced = DeltaSink._commit, []

    def race(self: Any) -> Any:
        # Not in the commit of `fast` itself, which runs in here.
        if len(raced) < commits and not (raced and raced[-1]):
            raced.append(True)  # `slow` has read the table, and looked at the sink
            fast()
            raced[-1] = False
            lake.arrive(14 + len(raced))
        return commit(self)

    lake.arrive(13)
    lake.arrive(14)
    monkeypatch.setattr(DeltaSink, "_commit", race)
    if commits == 1:
        assert "started over, as another job wrote its sink" in str(slow())
    else:
        with pytest.raises(ConcurrentWriteError, match="another job wrote .* Nothing was written"):
            slow()
        assert lake.rows() == {1: 1, 10: 2, 13: 1, 14: 1}
        slow()
    assert len(raced) == commits
    assert lake.rows() == {1: 1, 10: 2} | {13 + h: 1 for h in range(2 + commits)}


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("expired", [False, True])
def test_final_buckets_of_another_plan_are_not_passed_on(tmp_path, engine, expired) -> None:
    lake = Lake(tmp_path, engine)
    counts, peaks = lake.job(), lake.job(peak)
    counts()
    lake.arrive(13)
    counts()  # hour 10 is final here, and dropped from the state
    peaks()
    assert lake.rows() == {1: 1, 10: 4, 13: 1}
    if expired:
        lake.expire()
        peaks()
    lake.arrive(14)
    if expired:
        for _again in range(2):
            with pytest.raises(SinkKept, match="the plan changed"):
                counts()
        peaks()
        assert lake.rows() == {1: 1, 10: 4, 13: 1, 14: 1}
    else:
        counts()
        assert lake.rows() == {1: 1, 10: 2, 13: 1, 14: 1}


def test_final_buckets_kept_by_other_conditions_are_not_passed_on(tmp_path) -> None:
    lake = Lake(tmp_path)
    every = lake.job()
    some = lake.job(requires=[_.cpu < 4], on_violation="quarantine")
    every()
    lake.arrive(13)
    every()
    some()
    assert lake.rows() == {1: 1, 10: 1, 13: 1}
    lake.arrive(14)
    every()
    assert lake.rows() == {1: 1, 10: 2, 13: 1, 14: 1}


def test_a_job_alone_never_starts_over(tmp_path) -> None:
    lake = Lake(tmp_path)
    job = lake.job()
    for hour in (13, 14, 15):
        job()
        lake.arrive(hour)
    assert "started over" not in str(job())
    lake.expire()
    assert "started over" not in str(job())
    assert lake.rows() == {1: 1, 10: 2, 13: 1, 14: 1, 15: 1}


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("change", ["update", "add", "delete and update", "delete and vacuum"])
def test_another_writers_change_of_a_final_bucket_is_not_recorded(tmp_path, engine, change) -> None:
    """#5759: the job no longer holds the bucket, so it can't repair it."""
    lake = Lake(tmp_path, engine)
    job = lake.job()
    job()
    lake.arrive(13)
    job()
    own, table = DeltaTable(lake.out).version(), DeltaTable(lake.out)
    where = [f"hour = '{T0 + timedelta(hours=h)}'" for h in (1, 10)]
    if "delete" in change:
        table.delete(where[0])
    if "update" in change:
        table.update({"n": "99"}, predicate=where[1])
    if change == "add":
        row = table.to_pyarrow_table().slice(0, 1).to_pylist()[0] | {"hour": T0}
        write_deltalake(lake.out, pa.Table.from_pylist([row]), mode="append")
    if "vacuum" in change:
        table.vacuum(0, dry_run=False, enforce_retention_duration=False)
    left = lake.rows()
    lake.arrive(14)
    for _again in range(2):
        said = "may have changed" if "vacuum" in change else "changed"
        with pytest.raises(SinkKept, match=f"another writer {said} final buckets of hour"):
            job()
        assert lake.rows() == left
    if "vacuum" in change:
        return
    DeltaTable(lake.out).restore(own)
    job()
    assert lake.rows() == {1: 1, 10: 2, 13: 1, 14: 1}


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_rows_deleted_from_a_final_bucket_stay_deleted(tmp_path, engine) -> None:
    """Ruling 621: as a user deletes a person's rows for good. The refresh says
    how many, and a later job goes on from its record."""
    lake = Lake(tmp_path, engine)
    job = lake.job()
    job()
    lake.arrive(13)
    job()
    lake.expire()
    before = DeltaTable(lake.out).version()
    DeltaTable(lake.out).delete(f"hour = '{T0 + timedelta(hours=1)}'")
    lake.arrive(14)
    with pytest.warns(SverifyWarning, match=rf"deleted 1 row\(s\) .* commit, v{before}\. The"):
        report = job()
    assert "another writer deleted 1 row(s) from final buckets of hour" in str(report)
    left = {10: 2, 13: 1, 14: 1}
    assert lake.rows() == left
    with warnings.catch_warnings():
        warnings.simplefilter("error", SverifyWarning)
        job()
        again = lake.job()
        assert "resumed from" in str(again())
        lake.arrive(15)
        again()
    assert lake.rows() == left | {15: 1}
    DeltaTable(lake.out).restore(before)  # the rows that came back are another writer's
    with pytest.raises(SinkKept, match="another writer changed final buckets of hour"):
        again()


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("stop", [OSError, KeyboardInterrupt])
@pytest.mark.parametrize("lands", [True, False])
def test_a_refresh_that_stops_has_said_what_was_deleted(
    tmp_path, engine, monkeypatch, stop, lands
) -> None:
    """#6607: the commit leaves the deleted row out, so no later refresh can tell. Where the
    write didn't land, the next refresh finds the delete again and says so."""
    lake = Lake(tmp_path, engine)
    job = lake.job()
    job()
    lake.arrive(13)
    job()
    before = DeltaTable(lake.out).version()
    DeltaTable(lake.out).delete(f"hour = '{T0 + timedelta(hours=1)}'")
    lake.arrive(14)
    write = DeltaSink.write

    def stops(sink: Any, change: Any) -> Any:
        if lands:
            write(sink, change)
        raise stop("the connection is gone")

    said = rf"deleted 1 row\(s\) .* commit, v{before}\. The refresh records"
    with monkeypatch.context() as patch, pytest.warns(SverifyWarning, match=said):
        patch.setattr(DeltaSink, "write", stops)
        with pytest.raises(stop):
            job()
    left = {10: 2, 13: 1, 14: 1}
    with warnings.catch_warnings(record=True) as again:
        warnings.simplefilter("always")
        job()
        lake.job()()
    assert sum("deleted 1 row(s)" in str(w.message) for w in again) == (0 if lands else 1)
    assert lake.rows() == left


def test_another_writers_change_of_an_open_bucket_is_repaired(tmp_path) -> None:
    lake = Lake(tmp_path)
    job = lake.job()
    job()
    lake.arrive(13)
    job()
    lake.expire()
    DeltaTable(lake.out).delete(f"hour = '{T0 + timedelta(hours=13)}'")
    lake.arrive(14)
    job()
    assert lake.rows() == {1: 1, 10: 2, 13: 1, 14: 1}


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("change", ["created again", "restored"])
def test_final_buckets_of_a_source_that_is_another_table_stay_alone(
    tmp_path, engine, restart, change
) -> None:
    """#5917: a running job stops as a restarted one does, and writes no rows of
    the new table beside the old one's."""
    lake = Lake(tmp_path, engine)
    shutil.copytree(lake.samples, f"{lake.samples}.old")
    job = lake.job()
    job()
    lake.arrive(13)
    job()
    before = lake.rows()
    if change == "created again":
        shutil.rmtree(lake.samples)
        write_deltalake(
            lake.samples,
            lake._rows([(14, 1)]),
            configuration={"delta.enableChangeDataFeed": "true"},
        )
    else:
        shutil.rmtree(lake.samples)
        shutil.copytree(f"{lake.samples}.old", lake.samples)
    stops: Any = pytest.raises(SinkKept, match="holds final buckets of hour")
    if change == "restored" and not restart:  # its rows are back, below the watermark
        stops = pytest.raises(PreconditionError, match="before the watermark")
    for _again in range(2):
        with stops:
            (lake.job() if restart else job)()
        assert lake.rows() == before


def test_open_buckets_of_a_source_that_is_another_table_are_replaced(tmp_path) -> None:
    lake = Lake(tmp_path)
    write_deltalake(lake.samples, lake._rows([(1, 1)]), mode="overwrite")
    job = lake.job()
    job()
    shutil.rmtree(lake.samples)
    write_deltalake(lake.samples, lake._rows([(1.5, 1), (1.6, 1)]))
    job()
    assert lake.rows() == {1: 2}


class IcebergLake(Lake):
    """The sink is an Iceberg table."""

    def __init__(self, root: Any, engine: str = "duckdb") -> None:
        sql = pytest.importorskip("pyiceberg.catalog.sql")
        super().__init__(root, engine)
        self.catalog = sql.SqlCatalog("c", uri=f"sqlite:///{root}/c.db", warehouse=f"file://{root}")
        self.catalog.create_namespace("db")

    def sink(self) -> Any:
        return IcebergSink(self.catalog, "db.out")

    def stored(self) -> pa.Table:
        return self.catalog.load_table("db.out").scan().to_arrow()

    def append(self, rows: pa.Table) -> None:
        self.catalog.load_table("db.out").append(rows)

    def drop(self) -> None:
        self.catalog.drop_table("db.out")


def while_it_loads(monkeypatch: Any, *others: Callable[[], Any]) -> list[int]:
    """Runs each of `others` after a load of a node, before the job looks at its sink
    again: the first after the first load, and so on."""
    load, left, loads = _Stage._load, list(others), [0]

    def loaded(*args: Any, **kw: Any) -> Any:
        stage = load(*args, **kw)
        if not running:
            loads[0] += 1
            if left:
                running.append(True)
                try:
                    left.pop(0)()
                finally:
                    running.clear()
        return stage

    running: list[bool] = []
    monkeypatch.setattr(_Stage, "_load", staticmethod(loaded))
    return loads


both_lakes = pytest.mark.parametrize("kind", [Lake, IcebergLake])


@both_lakes
@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("sink", ["new", "changed by another writer", "new, restarted"])
def test_a_job_that_is_overtaken_as_it_loads_goes_on_from_the_other_one(
    tmp_path, monkeypatch, kind, engine, sink
) -> None:
    """#6469: it took the other job's commit for another writer's change, and stopped."""
    lake = kind(tmp_path, engine)
    other = lake.job()
    if sink == "changed by another writer":  # before any bucket is final
        DeltaTable(lake.samples).delete()
        other()
        lake.add_foreign()
        for hour in (1, 10, 10.5):
            lake.arrive(hour)
    lake.arrive(13)
    loads = while_it_loads(monkeypatch, other)
    job = lake.job()
    assert job().nodes[0].write.mode == "skipped"
    assert loads == [2]
    assert lake.rows() == {1: 1, 10: 2, 13: 1}
    if "restarted" in sink:
        job = lake.job()
    lake.arrive(14)
    job()
    assert lake.rows() == {1: 1, 10: 2, 13: 1, 14: 1}


@both_lakes
@pytest.mark.parametrize("buckets", ["none final yet", "none"])
def test_a_job_with_no_final_buckets_goes_on_from_the_other_one_too(
    tmp_path, monkeypatch, kind, buckets
) -> None:
    lake = kind(tmp_path)
    DeltaTable(lake.samples).delete()
    lake.arrive(0.5)

    def job() -> Callable[[], Any]:
        if buckets == "none final yet":
            return lake.job()

        @sv.transform()
        def plain(samples: Any) -> Any:
            return samples.group_by("cpu").aggregate(n=samples.count())

        node = plain(DeltaSource(lake.samples, name="samples")).write(lake.sink())
        return lambda: node.refresh(engine=lake.engine)

    while_it_loads(monkeypatch, job())
    assert job()().nodes[0].write.mode == "skipped"
    assert lake.stored().num_rows == 1


@both_lakes
def test_a_job_that_is_overtaken_twice_says_so(tmp_path, monkeypatch, kind) -> None:
    """Three jobs: the second try finds no state either, as the table was dropped before
    it, and is overtaken too."""
    lake = kind(tmp_path)
    lake.arrive(13)
    loads, build = while_it_loads(monkeypatch, lake.job(), lake.job()), _Stage.build
    job, stops = lake.job(), []

    def dropped(*args: Any, **kw: Any) -> Any:
        try:
            return build(*args, **kw)
        except ConcurrentWriteError:
            stops.append(True)
            if len(stops) == 1:
                lake.drop()
            raise

    monkeypatch.setattr(_Stage, "build", staticmethod(dropped))
    with pytest.raises(ConcurrentWriteError, match="another sverify job committed") as e:
        job()
    assert "Nothing was written" in str(e.value) and "new sink" not in str(e.value)
    assert (len(stops), loads) == (2, [2])
    assert lake.rows() == {1: 1, 10: 2, 13: 1}
    assert job().nodes[0].write.mode == "skipped"


def test_another_writers_change_after_the_other_jobs_commit_stops(tmp_path, monkeypatch) -> None:
    """On Delta: an Iceberg sink keeps no final buckets."""
    lake = Lake(tmp_path)
    lake.arrive(13)
    other = lake.job()

    def both() -> None:
        other()
        lake.expire()
        lake.meddle()

    while_it_loads(monkeypatch, both)
    with pytest.raises(SinkKept, match="another writer changed its rows"):
        lake.job()()
    assert lake.rows() == {1: 99, 10: 2, 13: 1}


def test_rows_that_expire_between_the_two_tries_stay_in_the_sink(tmp_path, monkeypatch) -> None:
    lake = Lake(tmp_path)
    lake.arrive(13)
    other = lake.job()

    def both() -> None:
        other()
        lake.expire()

    while_it_loads(monkeypatch, both)
    job = lake.job()
    job()
    lake.arrive(14)
    job()
    assert lake.rows() == {1: 1, 10: 2, 13: 1, 14: 1}


@both_lakes
def test_another_plan_that_commits_as_a_job_loads_stops_it_at_once(
    tmp_path, monkeypatch, kind
) -> None:
    """As at the write (ruling 567, amendment A): this job may be the older one."""
    lake = kind(tmp_path)
    lake.arrive(13)
    loads = while_it_loads(monkeypatch, lake.job(peak))
    with pytest.raises(ConcurrentWriteError, match="another plan committed"):
        lake.job()()
    assert loads == [1]
    assert lake.rows() == {1: 1, 10: 4, 13: 1}


@both_lakes
def test_an_empty_table_is_the_other_jobs_state_too(tmp_path, monkeypatch, kind) -> None:
    lake = kind(tmp_path)
    DeltaTable(lake.samples).delete()
    while_it_loads(monkeypatch, lake.job())
    job = lake.job()
    assert job().nodes[0].write.mode == "skipped"
    assert lake.stored().num_rows == 0
