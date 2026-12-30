"""A changed `arrives_within` never opens a bucket that the sink's record names final
(#6666, ruling 668)."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import PreconditionError

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from sverify.io import DeltaSink, DeltaSource  # noqa: E402
from sverify.nodes import SinkKept  # noqa: E402

ENGINES = [*DUCKDB_POLARS, pytest.param("spark", marks=pytest.mark.spark)]
DAY = datetime(2026, 1, 1)
WIDE = "P9D"


def rows(*given: tuple[int, float]) -> pa.Table:
    """Rows of (id, hour)."""
    at = [DAY + timedelta(hours=h) for _, h in given]
    ids = pa.array([i for i, _ in given], pa.int64())
    return pa.table({"id": ids, "ts": pa.array(at, pa.timestamp("us"))})


class Job:
    """An hourly count over a Delta table, whose hours 0 and 1 are final. Each refresh is a
    new job, with the bound and the policy given."""

    def __init__(self, root: Path, engine: str = "duckdb", policy: Any = "quarantine") -> None:
        self.src, self.out, self.engine, self.policy = str(root / "in"), str(root / "out"), engine, policy
        write_deltalake(self.src, rows((6, 0), (7, 1)))
        self.refresh()
        self.add((8, 4.5))
        self.refresh()
        assert self.counts() == {0: 1, 1: 1, 4: 1}

    def make(self, late: str | None = "PT1H", policy: Any = None, ids: bool = False) -> Any:
        bound = [] if late is None else [sv.arrives_within("ts", late)]

        @sv.transform(
            requires={"t": [sv.unique("id"), *bound]}, on_violation=policy or self.policy
        )
        def hourly(t: Any) -> Any:
            n = t.id.count() if ids else t.count()
            return t.group_by(hour=t.ts.truncate("h")).aggregate(n=n)

        return DeltaSource(self.src, name="t").pipe(hourly).write(DeltaSink(self.out))

    def refresh(self, *args: Any, **made: Any) -> Any:
        self.node = self.make(*args, **made)
        return self.node.refresh(engine=self.engine).nodes[0]

    def add(self, *given: tuple[int, float]) -> None:
        write_deltalake(self.src, rows(*given), mode="append")

    def delete(self, i: int) -> None:
        DeltaTable(self.src).delete(f"id = {i}")

    def counts(self) -> dict[int, int]:
        stored = DeltaTable(self.out).to_pyarrow_table().to_pylist()
        assert len({r["hour"] for r in stored}) == len(stored)
        return {r["hour"].hour: r["n"] for r in stored}

    def retention(self) -> Any:
        return self.node.sink.contract().retention


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("policy", ["quarantine", "error"])
@pytest.mark.parametrize("late", [WIDE, "PT30M"])
def test_a_final_bucket_outlives_a_changed_bound(tmp_path, engine, policy, late):
    job = Job(tmp_path, engine, policy)
    job.delete(6)
    job.refresh(late)
    assert job.counts() == {0: 1, 1: 1, 4: 1}
    assert job.retention()["expired"] == 1
    # A later job resumes from the record, and the next expiry is one too.
    job.add((9, 5))
    job.delete(7)
    assert "resumed" in str(job.refresh(late).started)
    assert job.counts() == {0: 1, 1: 1, 4: 1, 5: 1}
    assert job.retention()["expired"] == 2


@pytest.mark.parametrize("before, after", [("quarantine", "error"), ("error", "quarantine")])
@pytest.mark.parametrize("late", ["PT1H", WIDE])
def test_a_final_bucket_outlives_a_changed_policy(tmp_path, before, after, late):
    job = Job(tmp_path, policy=before)
    job.delete(6)
    job.refresh(late, after)
    assert job.counts() == {0: 1, 1: 1, 4: 1}
    assert job.retention()["expired"] == 1


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("policy", ["quarantine", "error"])
def test_a_wider_bound_lets_in_late_rows_of_open_buckets_alone(tmp_path, engine, policy):
    job = Job(tmp_path, engine, policy)
    job.add((9, 3.1))  # late by the old bound, and hour 3 is open
    job.refresh(WIDE)
    assert job.counts() == {0: 1, 1: 1, 3: 1, 4: 1}
    job.add((10, 0.5))  # hour 0 is final
    if policy == "error":
        with pytest.raises(PreconditionError, match="arrives_within"):
            job.refresh(WIDE)
    else:
        assert job.refresh(WIDE).held
    assert job.counts() == {0: 1, 1: 1, 3: 1, 4: 1}


@pytest.mark.parametrize("policy", ["quarantine", "error"])
def test_a_bound_that_is_removed(tmp_path, policy):
    job = Job(tmp_path, policy=policy)
    job.add((9, 5))
    job.refresh(None)  # nothing expired: every bucket is kept
    assert job.counts() == {0: 1, 1: 1, 4: 1, 5: 1}
    job.delete(6)
    for _ in range(2):
        with pytest.raises(SinkKept, match="final buckets"):
            job.refresh(None)
    assert job.counts() == {0: 1, 1: 1, 4: 1, 5: 1}


def test_a_bound_that_is_removed_at_the_delete(tmp_path):
    job = Job(tmp_path)
    job.delete(6)
    with pytest.raises(SinkKept, match="final buckets"):
        job.refresh(None)
    assert job.counts() == {0: 1, 1: 1, 4: 1}


def test_a_changed_query(tmp_path):
    job = Job(tmp_path)
    job.delete(6)
    job.refresh(WIDE, ids=True)
    assert job.counts() == {0: 1, 1: 1, 4: 1}
    job.delete(7)
    with pytest.raises(SinkKept, match="expired 1 of their rows"):
        job.refresh("PT2H", ids=True)


@pytest.mark.parametrize("lands", [False, True])
def test_a_first_write_that_stops(tmp_path, monkeypatch, lands):
    job = Job(tmp_path)
    job.delete(6)
    write = DeltaSink._write

    def stopped(self: Any, change: Any) -> Any:
        if lands:
            write(self, change)
        raise OSError("lost")

    with monkeypatch.context() as m:
        m.setattr(DeltaSink, "_write", stopped)
        with pytest.raises(OSError, match="lost"):
            job.refresh(WIDE)
    job.refresh(WIDE)
    assert job.counts() == {0: 1, 1: 1, 4: 1}
    assert job.retention()["expired"] == 1


def test_a_row_of_a_final_bucket_that_was_set_aside_later(tmp_path):
    """The sink's bucket keeps its row though both copies of its key are aside (ruling 569)."""
    job = Job(tmp_path)
    job.add((6, 5))
    job.refresh()
    assert job.counts() == {0: 1, 1: 1, 4: 1}
    job.refresh(WIDE)
    assert job.counts() == {0: 1, 1: 1, 4: 1}
