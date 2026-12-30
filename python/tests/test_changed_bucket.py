"""A changed bucket width never opens time that the sink's record names final (#6679,
ruling 671)."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from sverify.io import DeltaSink, DeltaSource  # noqa: E402
from sverify.nodes import SinkKept  # noqa: E402

ENGINES = [*DUCKDB_POLARS, pytest.param("spark", marks=pytest.mark.spark)]
DAY = datetime(2026, 1, 1)  # 7-day buckets start here too
BUCKETS: dict[str, Any] = {
    "hour": lambda ts: ts.truncate("h"),
    "day": lambda ts: ts.truncate("D"),
    "half": lambda ts: ts.bucket(hours=12),
    "week": lambda ts: ts.bucket(days=7),
    "shifted": lambda ts: ts.bucket(days=1, offset=ibis.interval(hours=6)),
    "month": lambda ts: ts.truncate("M"),
}


class Job:
    """A count per bucket over a Delta table, with the rows 1 and 2 at 5:00 and 7:00 of the
    first day, which are final once row 3 is read. Each refresh is a new job."""

    def __init__(
        self, root: Path, unit: str, last: float, engine: str = "duckdb", policy: Any = "error"
    ) -> None:
        self.src, self.out = str(root / "in"), str(root / "out")
        self.engine, self.policy = engine, policy
        self.add((1, 5), (2, 7))
        self.refresh(unit)
        self.add((3, last))
        self.refresh(unit)
        assert self.retention()["expired"] == 0 and self.end() > DAY

    def make(self, unit: str, late: str | None = "PT1H", out: str = "", more: bool = False) -> Any:
        bound = [] if late is None else [sv.arrives_within("ts", late)]
        bound += [_.ts >= datetime(2000, 1, 1), _.ts < datetime(2100, 1, 1)]

        @sv.transform(requires={"t": [sv.unique("id"), *bound]}, on_violation=self.policy)
        def counted(t: Any) -> Any:
            last = {"last": t.id.max()} if more else {}
            return t.group_by(b=BUCKETS[unit](t.ts)).aggregate(n=t.count(), **last)

        return DeltaSource(self.src, name="t").pipe(counted).write(DeltaSink(self.out + out))

    def refresh(self, *args: Any, **made: Any) -> Any:
        self.node = self.make(*args, **made)
        return self.node.refresh(engine=self.engine).nodes[0]

    def add(self, *given: tuple[int, float]) -> None:
        at = [DAY + timedelta(hours=h) for _, h in given]
        ids = pa.array([i for i, _ in given], pa.int64())
        table = pa.table({"id": ids, "ts": pa.array(at, pa.timestamp("us"))})
        write_deltalake(self.src, table, mode="append")

    def delete(self, i: int) -> None:
        DeltaTable(self.src).delete(f"id = {i}")

    def counts(self, out: str = "") -> dict[float, int]:
        """The count per bucket, by its start in hours."""
        stored = DeltaTable(self.out + out).to_pyarrow_table().to_pylist()
        return {(r["b"] - DAY) / timedelta(hours=1): r["n"] for r in stored}

    def retention(self) -> Any:
        return DeltaSink(self.out).contract().retention  # type: ignore[union-attr]

    def end(self) -> datetime:
        kept = self.retention()
        end = datetime.fromisoformat(kept["final_before"])
        assert end > datetime.fromisoformat(kept["final_through"])
        return end


NARROWER = [("day", "hour", 30), ("week", "day", 7 * 24 + 30), ("week", "half", 7 * 24 + 30)]
AFTER = {"hour": {5: 1, 7: 1}, "day": {0: 2}, "half": {0: 2}}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("policy", ["quarantine", "error"])
@pytest.mark.parametrize("late", ["PT1H", "PT30M", "P20D"])
@pytest.mark.parametrize("old, new, last", NARROWER)
def test_narrower_buckets_keep_the_final_time(tmp_path, engine, policy, late, old, new, last):
    job = Job(tmp_path, old, last, engine, policy)
    end = job.end()
    job.delete(1)
    job.refresh(new, late)
    kept = {k: n for k, n in job.counts().items() if k < 24}
    assert kept == AFTER[new]
    assert job.end() >= end and job.retention()["expired"] == 1
    # A later job resumes from that record, and the next deletion is an expiry too.
    job.delete(2)
    assert "resumed" in str(job.refresh(new, late).started)
    assert {k: n for k, n in job.counts().items() if k < 24} == kept
    assert job.end() >= end and job.retention()["expired"] == 2


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("policy", ["quarantine", "error"])
@pytest.mark.parametrize("before", [False, True])
def test_narrower_buckets_without_a_bound(tmp_path, engine, policy, before):
    """The bound goes in the same step, or `before` it."""
    job = Job(tmp_path, "day", 30, engine, policy)
    end = job.end()
    if before:
        job.refresh("day", None)
        assert job.end() == end
    stored = job.counts()
    job.delete(1)
    for _again in range(2):
        with pytest.raises(SinkKept, match="final buckets"):
            job.refresh("hour", None)
        assert job.counts() == stored == {0: 2, 24: 1}


def test_narrower_buckets_without_a_bound_go_on_where_nothing_goes(tmp_path):
    job = Job(tmp_path, "day", 30)
    end = job.end()
    job.refresh("hour", None)
    assert job.counts() == {5: 1, 7: 1, 30: 1} and job.end() == end
    job.add((4, 31))
    job.refresh("hour", None)
    job.delete(2)
    with pytest.raises(SinkKept, match="final buckets"):
        job.refresh("hour", None)
    assert job.counts() == {5: 1, 7: 1, 30: 1, 31: 1} and job.end() == end


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("late", [None, "PT1H", "P20D"])
@pytest.mark.parametrize(
    "old, new, says",
    [
        ("hour", "day", "final before 2026-01-01T08:00:00 and open after"),
        ("day", "shifted", "final before 2026-01-02T00:00:00 and open after"),
        ("day", "month", "no buckets of a fixed width"),
    ],
)
def test_a_bucket_across_the_end_stops(tmp_path, engine, late, old, new, says):
    job = Job(tmp_path, old, 30 if old == "day" else 9.5, engine)
    stored, kept = job.counts(), job.retention()
    for _again in range(2):
        with pytest.raises(SinkKept, match=says):
            job.refresh(new, late)
        assert job.counts() == stored and job.retention() == kept
    job.refresh(old, late)  # as it was, it goes on
    assert job.counts() == stored


@pytest.mark.parametrize("late", [None, "PT1H", "P20D"])
def test_wider_buckets_that_end_with_the_final_time(tmp_path, late):
    job = Job(tmp_path, "hour", 25.5)
    job.add((4, 24.6))
    job.add((5, 25.1))
    job.refresh("hour")
    assert job.end() == DAY + timedelta(days=1)
    job.refresh("day", late)
    assert job.counts() == {0: 2, 24: 3}


@pytest.mark.parametrize("lands", [False, True])
@pytest.mark.parametrize("late", ["PT1H", "P20D"])
def test_a_first_write_that_stops(tmp_path, monkeypatch, lands, late):
    job = Job(tmp_path, "day", 30)
    end = job.end()
    job.delete(1)
    write = DeltaSink._write

    def stopped(self: Any, change: Any) -> Any:
        if lands:
            write(self, change)
        raise OSError("lost")

    with monkeypatch.context() as m:
        m.setattr(DeltaSink, "_write", stopped)
        with pytest.raises(OSError, match="lost"):
            job.refresh("hour", late)
        running = job.node
    assert job.end() >= end
    running.refresh(engine=job.engine)  # the same job goes on
    assert job.counts() == {5: 1, 7: 1, 30: 1} and job.end() >= end
    job.refresh("hour", late)
    assert job.counts() == {5: 1, 7: 1, 30: 1} and job.retention()["expired"] == 1


@pytest.mark.parametrize("late", ["PT1H", "P20D"])
def test_a_second_job_commits_in_between(tmp_path, late):
    job = Job(tmp_path, "day", 30)
    end = job.end()
    job.refresh("hour", late)
    first = job.node
    job.add((4, 31))
    job.refresh("hour", late)
    job.delete(1)
    first.refresh(engine=job.engine)
    assert job.counts() == {5: 1, 7: 1, 30: 1, 31: 1}
    assert job.end() >= end and job.retention()["expired"] == 1


def test_two_sinks_whose_records_end_apart(tmp_path):
    """The later end decides for a job that writes both."""
    job = Job(tmp_path, "day", 30)
    job.make("day", out="-ahead").refresh(engine=job.engine)
    job.add((4, 60))
    job.make("day", out="-ahead").refresh(engine=job.engine)  # the second day is final there
    job.delete(3)
    job.make("hour", "P20D", out="-ahead").refresh(engine=job.engine)
    assert job.counts("-ahead") == {5: 1, 7: 1, 30: 1, 60: 1}
    job.refresh("hour", "P20D")  # this sink's second day was open
    assert job.counts() == {5: 1, 7: 1, 60: 1}


def test_another_measure_equals_a_new_node(tmp_path):
    job = Job(tmp_path, "day", 30)
    job.refresh("day", more=True)
    job.make("day", more=True, out="-new").refresh(engine=job.engine)
    old, new = (DeltaTable(job.out + o).to_pyarrow_table().sort_by("b") for o in ("", "-new"))
    assert old.equals(new.select(old.schema.names)) and old["last"].to_pylist() == [2, 3]


@pytest.mark.parametrize("unread", [False, True])
@pytest.mark.parametrize("bound", [False, True])
def test_a_record_without_the_end(tmp_path, unread, bound):
    """Released 0.13.0 wrote the sink, and the source has a deletion it hasn't read, or none.
    A changed query stops, until the unchanged node has stored the end."""
    formats = pytest.importorskip("sverify_dev.formats")
    from test_formats import _restart

    folder, job, stored = _restart("0.13.0", "hourly", tmp_path)
    (folder / "stored/_delta_log/00000000000000000003.json").unlink()
    if not unread:
        (folder / "samples/_delta_log/00000000000000000002.json").unlink()
    before = stored()
    assert "final_before" not in before[1].retention and before[1].retention["expired"] == 0

    @sv.transform(requires={"samples": [sv.arrives_within("ts", "P9D")] if bound else []})
    def changed(samples: Any) -> Any:
        return samples.group_by(samples.ts.truncate("m").name("bucket")).aggregate(
            n=samples.count(), cpu=samples.cpu.sum()
        )

    for _again in range(2):
        with pytest.raises(SinkKept, match="Refresh once with the unchanged node"):
            job(changed).refresh()
        assert stored() == before
    job(formats.RESTART["hourly"]).refresh()  # with or without a row to write
    rows, record = stored()
    assert rows == before[0]
    assert record.retention["final_before"] == "2026-11-03T03:00:00"
    if unread:
        with pytest.raises(SinkKept, match="expired 4 of their rows"):
            job(changed).refresh()
        assert stored()[0] == rows
    else:
        job(changed).refresh()
        assert len(stored()[0]) > len(rows)
        version = DeltaTable(str(folder / "stored")).version()
        job(changed).refresh()  # nothing to store: no commit
        assert DeltaTable(str(folder / "stored")).version() == version
