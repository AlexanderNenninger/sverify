"""A changed bucket width never opens time that the sink's record names final (#6679,
ruling 671)."""

from __future__ import annotations

import json
import shutil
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

from _upgrade import DATA, load_nodes  # noqa: E402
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


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize(
    "change, final",
    [
        ("bucket renamed", False),  # refused over final buckets
        *((c, f) for c in ("measure as text", "measure added") for f in (False, True)),
    ],
)
def test_an_earlier_job_goes_on_after_a_changed_query(tmp_path, engine, change, final):
    """While no bucket was final, the earlier job read the stored rows by its own columns: a raw
    `KeyError` or `ArrowInvalid`, or a column of the other job's that stayed (#6704)."""

    def job(changed: bool) -> Any:
        @sv.transform(requires={"t": [sv.unique("id"), sv.arrives_within("ts", "PT1H")]})
        def counted(t: Any) -> Any:
            how = change if changed else ""
            n: dict[str, Any] = {"n": t.count()}
            if how == "measure as text":
                n = {"n": t.count().cast("string")}
            elif how == "measure added":
                n["last"] = t.id.max()
            return t.group_by(**{"h" if how == "bucket renamed" else "b": t.ts.truncate("h")}).agg(
                **n
            )

        return counted(DeltaSource(tmp_path / "in", name="t")).write(DeltaSink(tmp_path / "out"))

    def add(*given: tuple[int, float]) -> None:
        at = pa.array([DAY + timedelta(hours=h) for _i, h in given], pa.timestamp("us"))
        rows = pa.table({"id": pa.array([i for i, _h in given], pa.int64()), "ts": at})
        write_deltalake(tmp_path / "in", rows, mode="append")

    def stored() -> list[dict[str, Any]]:
        rows = DeltaTable(tmp_path / "out").to_pyarrow_table().to_pylist()
        return sorted(rows, key=lambda r: str(r.get("b", r.get("h"))))

    def hours(*n: tuple[int, int]) -> list[dict[str, Any]]:
        return [{"b": DAY + timedelta(hours=h), "n": k} for h, k in n]

    add((1, 0), (2, 0.25), *([(3, 3.5)] if final else []))
    first, second = job(False), job(True)
    first.refresh(engine=engine)
    want = hours((0, 2), (3, 1)) if final else hours((0, 2))
    assert stored() == want
    second.refresh(engine=engine)
    assert stored() != want
    first.refresh(engine=engine)
    assert stored() == want
    add((4, 3.75), (5, 5.5))
    first.refresh(engine=engine)
    want = hours((0, 2), (3, 2 if final else 1), (5, 1))
    assert stored() == want
    if change == "bucket renamed":  # by now a bucket is final
        with pytest.raises(SinkKept, match="holds final buckets of b"):
            second.refresh(engine=engine)
    else:
        second.refresh(engine=engine)
    job(False).refresh(engine=engine)
    assert stored() == want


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


def _fixture(tmp_path: Path) -> Any:
    """The sink `hourly` that the released 0.13.0 wrote, whose source has a deletion of final
    rows that the sink's record hasn't read."""
    from test_formats import _restart

    folder, job, stored = _restart("0.13.0", "hourly", tmp_path)
    (folder / "stored/_delta_log/00000000000000000003.json").unlink()
    kept = stored()[1].retention
    assert "final_before" not in kept and kept["expired"] == 0
    return folder, job, stored


def _samples(unit: str, late: str | None) -> Any:
    @sv.transform(requires={"samples": [sv.arrives_within("ts", late)] if late else []})
    def changed(samples: Any) -> Any:
        bucket = samples.ts.truncate(unit).name("bucket")
        return samples.group_by(bucket).aggregate(n=samples.count(), cpu=samples.cpu.sum())

    return changed


@pytest.mark.parametrize("unread", [False, True])
def test_an_old_record_without_a_bound_stops_a_changed_query(tmp_path, unread):
    """Until the unchanged node has stored the end, with or without a row to write."""
    formats = pytest.importorskip("sverify_dev.formats")
    folder, job, stored = _fixture(tmp_path)
    if not unread:
        (folder / "samples/_delta_log/00000000000000000002.json").unlink()
    before, changed = stored(), _samples("m", None)
    for _again in range(2):
        with pytest.raises(SinkKept, match="new sink.* or go back to the earlier release"):
            job(changed).refresh()
        assert stored() == before
    job(formats.RESTART["hourly"]).refresh()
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


def test_an_old_record_with_a_bound_goes_on(tmp_path):
    """The node's own bucket that starts where the last final one does gives the end."""
    folder, job, stored = _fixture(tmp_path)
    (folder / "samples/_delta_log/00000000000000000002.json").unlink()
    job(_samples("h", "PT2H")).refresh()  # another query, with the same buckets
    assert stored()[1].retention["final_before"] == "2026-11-03T03:00:00"


@pytest.mark.parametrize("late", [None, "PT2H", "P9D"])
def test_an_old_record_whose_last_bucket_starts_inside_a_new_one(tmp_path, late):
    _folder, job, stored = _fixture(tmp_path)
    before = stored()
    for _again in range(2):
        with pytest.raises(SinkKept, match="no bucket now that starts at 2026-11-03T02:00:00"):
            job(_samples("D", late)).refresh()
        assert stored() == before


@pytest.mark.parametrize("bound", [True, False])
@pytest.mark.parametrize("folder, engine", [("unread_columns", "polars"), ("wide_keys", "duckdb")])
def test_a_plan_that_sverify_reads_otherwise(tmp_path, monkeypatch, folder, engine, bound):
    """The released 0.13.0 wrote the sink, and gave the node's plan another digest (rulings
    648, 651). With a bound it is computed again once; without one it stops."""
    pytest.importorskip(engine)
    nodes = load_nodes(folder)
    of = DATA / folder / "tables-0.13.0" / (engine if folder == "wide_keys" else "")
    root, name = tmp_path / "t", "feed-hourly"
    shutil.copytree(of, root)
    (root / "feed.json").write_text(json.dumps([*range(1, 12)]))  # one row is new
    sink = DeltaSink(str(root / name))
    before = sink.contract()
    assert before is not None and before.retention is not None
    assert "final_before" not in before.retention
    through = before.retention["final_through"]
    if bound:
        assert "the plan changed" in str(nodes.node(name, root).refresh(engine=engine))
        record = sink.contract()
        assert record is not None and record.retention is not None
        end = datetime.fromisoformat(through) + timedelta(hours=1)
        assert datetime.fromisoformat(record.retention["final_before"]) >= end
        assert "resumed from" in str(nodes.node(name, root).refresh(engine=engine))  # once
    else:

        @sv.transform(requires={})
        def unbound(w: Any) -> Any:
            wide = {"o": w.a.cast("int64")} if folder == "wide_keys" else {}
            return w.group_by(h=w.ts.truncate("h"), **wide).aggregate(n=w.count())

        monkeypatch.setattr(nodes, "_hourly", unbound)
        stored = DeltaTable(str(root / name)).version()
        for _again in range(2):
            with pytest.raises(SinkKept, match="or how sverify reads it.*no arrives_within"):
                nodes.node(name, root).refresh(engine=engine)
        assert DeltaTable(str(root / name)).version() == stored
