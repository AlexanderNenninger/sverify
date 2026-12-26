"""Quarantine over final time buckets (#5890, ruling 569): a final bucket stays as it is,
and a row that a quarantine moves is neither expired nor late."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from sverify.io import DeltaSink, DeltaSource  # noqa: E402
from sverify.nodes import SinkKept  # noqa: E402

DAY = datetime(2026, 1, 1)
CDF = {"delta.enableChangeDataFeed": "true"}


def rows(*given: tuple[int, float]) -> pa.Table:
    """Rows of (id, hour)."""
    at = [DAY + timedelta(hours=h) for _, h in given]
    ids = pa.array([i for i, _ in given], pa.int64())
    return pa.table({"id": ids, "ts": pa.array(at, pa.timestamp("us"))})


class Job:
    """An hourly count over a Delta table; with `restart`, each refresh is a new job."""

    def __init__(self, root: Path, *, restart: bool = True, key: Any = sv.unique, **refresh: Any):
        self.src, self.out = str(root / "in"), str(root / "out")
        self.restart, self.key, self.how = restart, key, refresh
        self.node: Any = None

    def make(self, ids: bool = False, late: str = "PT1H", most: int = 100) -> Any:
        @sv.transform(
            requires={"t": [self.key("id"), sv.arrives_within("ts", late), sv.max_rows(most)]},
            on_violation="quarantine",
        )
        def hourly(t: Any) -> Any:
            n = t.id.count() if ids else t.count()
            return t.group_by(hour=t.ts.truncate("h")).aggregate(n=n)

        return DeltaSource(self.src, name="t").pipe(hourly).write(DeltaSink(self.out))

    def add(self, *given: tuple[int, float], **made: Any) -> Any:
        new = not Path(self.src).exists()
        how: dict[str, Any] = {"configuration": CDF} if new else {"mode": "append"}
        write_deltalake(self.src, rows(*given), **how)
        return self.refresh(**made)

    def delete(self, hour: float, **made: Any) -> Any:
        DeltaTable(self.src).delete(f"ts = '{DAY + timedelta(hours=hour)}'")
        return self.refresh(**made)

    def refresh(self, **made: Any) -> Any:
        if self.node is None or self.restart:
            self.node = self.make(**made)
        done = self.node.refresh(**self.how)
        assert not done.nodes[0].held, str(done)
        return done

    def counts(self) -> dict[int, int]:
        stored = DeltaTable(self.out).to_pyarrow_table().to_pylist()
        assert len({r["hour"] for r in stored}) == len(stored)
        return {r["hour"].hour: r["n"] for r in stored}

    def retention(self) -> dict[str, Any]:
        return self.node.sink.contract().retention


def published(job: Job) -> Any:
    """Id 7 is in hour 0, which is final, and comes again at hour 5."""
    job.add((7, 0))
    job.add((8, 4))
    return job.add((7, 5))


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("key", [sv.unique, sv.key])
def test_a_row_set_aside_after_its_bucket_was_final_stays_there(tmp_path, engine, restart, key):
    job = Job(tmp_path, restart=restart, key=key, engine=engine)
    done = published(job)
    assert job.counts() == {0: 1, 4: 1}
    *_, q = done.nodes[0].quarantine
    assert (q.quarantined, q.retracted, q.retracted_final) == (2, 1, 1)
    assert "1 already published, 1 of them kept in final time buckets" in str(q)
    assert "expired" not in str(done)
    assert job.retention()["expired"] == 0 and job.retention()["set_aside"] == 1
    job.add((9, 6))
    assert job.counts() == {0: 1, 4: 1, 6: 1}
    assert job.retention()["set_aside"] == 1


@pytest.mark.parametrize("restart", [False, True])
def test_a_changed_plan_over_the_complete_source_is_computed_again(tmp_path, restart):
    """The recomputation leaves the row out, as the source still holds every row."""
    job = Job(tmp_path, restart=restart)
    published(job)
    job.restart = True
    done = job.refresh(ids=True)
    assert str(done.nodes[0].started).startswith("computed")
    assert job.counts() == {4: 1}


@pytest.mark.parametrize("late", ["PT1H", "PT4H"])
def test_a_second_copy_before_the_bucket_is_final_sets_both_aside(tmp_path, late):
    """Also where the first is before the watermark, in a bucket that is still open."""
    job = Job(tmp_path)
    job.add((7, 0.25), (6, 0.5), late=late)
    job.add((8, 1.4 if late == "PT1H" else 4.4), late=late)
    done = job.add((7, 1.45 if late == "PT1H" else 4.45), late=late)
    *_, q = done.nodes[0].quarantine
    assert (q.retracted, q.retracted_final) == (1, 0)
    assert job.counts() == {0: 1, (1 if late == "PT1H" else 4): 1}
    assert "set_aside" not in job.retention() and job.retention()["expired"] == 0
    other = Job(tmp_path)
    other.out = str(tmp_path / "again")
    other.refresh(late=late)
    assert other.counts() == job.counts()


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("restart", [False, True])
def test_a_released_row_is_not_late(tmp_path, engine, restart):
    """The user deletes the second copy: the node was held for good."""
    job = Job(tmp_path, restart=restart, engine=engine)
    published(job)
    *_, q = job.delete(5).nodes[0].quarantine
    assert (q.released, q.released_final, q.total) == (1, 1, 0)
    assert "1 released (1 into final time buckets, which stay as they are)" in str(q)
    assert job.counts() == {0: 1, 4: 1} and job.retention()["expired"] == 0
    job.add((9, 6))
    assert job.counts() == {0: 1, 4: 1, 6: 1}
    job.restart = True
    job.refresh(ids=True)  # computed again, it counts the row
    assert job.counts() == {0: 1, 4: 1, 6: 1}


@pytest.mark.parametrize("restart", [False, True])
def test_a_released_row_does_not_reach_a_final_bucket(tmp_path, restart):
    """Both copies were set aside while the hour was open; one goes when it is final.
    The source deleted it from a final bucket, so a recomputation is refused."""
    job = Job(tmp_path, restart=restart)
    job.add((7, 0), (7, 0.5))
    job.add((8, 4))
    *_, q = job.delete(0.5).nodes[0].quarantine
    assert (q.released, q.released_final) == (1, 1)
    job.add((9, 5))
    assert job.counts() == {4: 1, 5: 1}
    job.restart = True
    with pytest.raises(SinkKept, match="expired 1 of their rows"):
        job.refresh(ids=True)
    assert job.counts() == {4: 1, 5: 1}


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("final", [False, True], ids=["second open", "second final"])
def test_a_source_that_expires_a_row_set_aside(tmp_path, restart, final):
    """The bucket may hold the only copy, so a changed plan doesn't replace it."""
    job = Job(tmp_path, restart=restart)
    published(job)
    if final:
        job.add((9, 20))
    done = job.delete(0)
    assert "1 expired row(s) deleted from final buckets" in str(done)
    assert job.retention()["expired"] == 1
    # The other copy is released, into its hour where that is open.
    held = {0: 1, 4: 1, 20: 1} if final else {0: 1, 4: 1, 5: 1}
    assert job.counts() == held
    job.restart = True
    with pytest.raises(SinkKept, match="expired 1 of their rows .what sverify counted before 0.13"):
        job.refresh(ids=True)
    assert job.counts() == held


def test_a_new_row_before_the_watermark_still_holds_the_node(tmp_path):
    job = Job(tmp_path)
    published(job)
    write_deltalake(job.src, rows((10, 1)), mode="append")
    done = job.make().refresh()
    assert "held: 1 inserted row(s) of t violate arrives_within" in str(done)
    assert job.counts() == {0: 1, 4: 1}


@pytest.mark.parametrize("restart", [False, True])
def test_a_late_copy_set_aside_on_arrival_does_not_reach_a_final_bucket(tmp_path, restart):
    """Quarantine sets the late copy aside before its time is judged, so it doesn't hold
    the node. Released, it is left out of its final bucket, and the report counts it."""
    job = Job(tmp_path, restart=restart)
    job.add((6, 0))
    job.add((7, 4))
    job.add((8, 5))
    done = job.add((8, 0.5))
    assert "held" not in str(done)
    assert job.counts() == {0: 1, 4: 1}
    done = job.delete(5)
    assert "held" not in str(done)
    assert job.counts() == {0: 1, 4: 1}
    assert done.nodes[-1].quarantine[-1].released_final == 1
    job.restart = True
    job.refresh(ids=True)  # computed again over the complete source, it counts the row
    assert job.counts() == {0: 2, 4: 1}


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("count", ["set_aside", "expired"])
def test_a_held_batch_counts_its_rows_once(tmp_path, restart, count):
    """The record adds up what was applied, however often the batch was held before."""
    job = Job(tmp_path, restart=restart)
    job.add((7, 0), most=4)
    job.add((8, 4), most=4)
    if count == "expired":
        DeltaTable(job.src).delete("id = 7")
    more = (7, 5), (9, 5), (10, 5), (11, 5), (12, 5)
    write_deltalake(job.src, rows(*more), mode="append")
    for _ in range(2):
        node = job.make(most=4) if restart else job.node
        assert "held" in str(node.refresh())
    DeltaTable(job.src).delete("id > 9")
    job.refresh(most=4)
    assert job.counts() == {0: 1, 4: 1, 5: 1 if count == "set_aside" else 2}
    other = "expired" if count == "set_aside" else "set_aside"
    assert job.retention()[count] == 1 and not job.retention().get(other)
