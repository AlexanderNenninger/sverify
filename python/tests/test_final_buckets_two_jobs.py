"""Two running jobs that write one sink with final buckets, over a table whose
rows expire (#5864): neither deletes nor passes on what the other one stored."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import ConcurrentWriteError, PreconditionError
from sverify.io import DeltaSink, DeltaSource
from sverify.nodes import SinkKept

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

        node = hourly(source(self.samples, name="samples")).write(DeltaSink(self.out))
        return lambda: node.refresh(engine=self.engine)

    def arrive(self, hour: float) -> None:
        write_deltalake(self.samples, self._rows([(hour, 1)]), mode="append")

    def expire(self) -> None:
        """Drop the rows of hour 10."""
        late = T0 + timedelta(hours=11)
        DeltaTable(self.samples).delete(f"ts < '{late}' and ts > '{T0 + timedelta(hours=2)}'")

    def rows(self) -> dict[int, int]:
        rows = DeltaTable(self.out).to_pyarrow_table().to_pylist()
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


def unguarded(job: Callable[[], Any]) -> Callable[[], Any]:
    """`job` as releases before the guard ran it (`nodes._may_replace`): it
    replaces the sink's rows, also those of final buckets."""

    def run() -> Any:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr("sverify.nodes._may_replace", lambda *_, **__: None)
            return job()

    return run


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("expired", [False, True])
def test_final_buckets_of_another_plan_are_not_passed_on(tmp_path, engine, expired) -> None:
    lake = Lake(tmp_path, engine)
    counts, peaks = lake.job(), lake.job(peak)
    counts()
    lake.arrive(13)
    counts()  # hour 10 is final here, and dropped from the state
    with pytest.raises(SinkKept, match="the plan changed.*final time buckets"):
        peaks()
    assert lake.rows() == {1: 1, 10: 2, 13: 1}
    unguarded(peaks)()
    assert lake.rows() == {1: 1, 10: 4, 13: 1}
    if expired:
        lake.expire()
        peaks()
    lake.arrive(14)
    for _again in range(2):
        with pytest.raises(SinkKept, match="the plan changed"):
            counts()
    peaks()
    assert lake.rows() == {1: 1, 10: 4, 13: 1, 14: 1}


def test_final_buckets_kept_by_other_conditions_are_not_passed_on(tmp_path) -> None:
    lake = Lake(tmp_path)
    every = lake.job()
    some = lake.job(requires=[_.cpu < 4], on_violation="quarantine")
    every()
    lake.arrive(13)
    every()
    with pytest.raises(SinkKept, match="the conditions that set rows aside changed"):
        some()
    unguarded(some)()
    assert lake.rows() == {1: 1, 10: 1, 13: 1}
    lake.arrive(14)
    with pytest.raises(SinkKept, match="the conditions that set rows aside changed"):
        every()
    assert lake.rows() == {1: 1, 10: 1, 13: 1}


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
@pytest.mark.parametrize("change", ["delete", "update"])
def test_another_writers_change_of_a_final_bucket_is_not_recorded(tmp_path, engine, change) -> None:
    """#5759: the job no longer holds the bucket, so it can't repair it."""
    lake = Lake(tmp_path, engine)
    job = lake.job()
    job()
    lake.arrive(13)
    job()
    own, where = DeltaTable(lake.out).version(), f"hour = '{T0 + timedelta(hours=10)}'"
    if change == "delete":
        DeltaTable(lake.out).delete(where)
    else:
        DeltaTable(lake.out).update({"n": "99"}, predicate=where)
    left = lake.rows()
    lake.arrive(14)
    for _again in range(2):
        with pytest.raises(SinkKept, match="another writer changed final buckets of hour"):
            job()
        assert lake.rows() == left
    DeltaTable(lake.out).restore(own)
    job()
    assert lake.rows() == {1: 1, 10: 2, 13: 1, 14: 1}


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
