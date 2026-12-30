"""A changed `arrives_within` never opens a bucket that the sink's record names final
(#6666, ruling 668)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import AuditError, PreconditionError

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
        self.src, self.out = str(root / "in"), str(root / "out")
        self.engine, self.policy = engine, policy
        write_deltalake(self.src, rows((6, 0), (7, 1)))
        self.refresh()
        self.add((8, 4.5))
        self.refresh()
        assert self.counts() == {0: 1, 1: 1, 4: 1}

    def make(
        self,
        late: str | None = "PT1H",
        policy: Any = None,
        ids: bool = False,
        name: str = "hour",
        out: str = "",
        total: bool = False,
        unit: Any = "h",
    ) -> Any:
        bound = [] if late is None else [sv.arrives_within("ts", late)]

        @sv.transform(requires={"t": [sv.unique("id"), *bound]}, on_violation=policy or self.policy)
        def hourly(t: Any) -> Any:
            n = t.id.count() if ids else t.count()
            if total:
                return t.aggregate(n=n)
            return t.group_by(**{name: t.ts.truncate(unit)}).aggregate(n=n)

        return DeltaSource(self.src, name="t").pipe(hourly).write(DeltaSink(self.out + out))

    def refresh(self, *args: Any, audit: bool = False, **made: Any) -> Any:
        self.node = self.make(*args, **made)
        return self.node.refresh(engine=self.engine, audit=audit).nodes[0]

    def add(self, *given: tuple[int, float]) -> None:
        write_deltalake(self.src, rows(*given), mode="append")

    def delete(self, i: int) -> None:
        DeltaTable(self.src).delete(f"id = {i}")

    def counts(self, out: str = "") -> dict[int, int]:
        stored = DeltaTable(self.out + out).to_pyarrow_table().to_pylist()
        assert len({r["hour"] for r in stored}) == len(stored)
        return {r["hour"].hour: r["n"] for r in stored}

    def retention(self) -> Any:
        return self.node.sink.contract().retention


@pytest.mark.parametrize("engine", ENGINES)
def test_an_audit_after_the_bound_is_removed(tmp_path, engine):
    """The sink has the only copy of hour 0, so the audit leaves the final hours out (#6673)."""
    job = Job(tmp_path, engine, "error")
    job.delete(6)
    job.refresh()
    assert job.retention()["expired"] == 1
    for _again in range(2):
        started = str(job.refresh(None, audit=True).started)
        assert "audit: matches recomputation; final buckets through 2026-01-01T0" in started
        assert job.counts() == {0: 1, 1: 1, 4: 1}
    # With an audit or without, new rows have the node computed again, which hour 0 stops.
    job.add((9, 4.6))
    for audit in (False, True):
        with pytest.raises(SinkKept, match="final buckets of hour"):
            job.refresh(None, audit=audit)
    assert job.counts() == {0: 1, 1: 1, 4: 1}


def test_an_audit_compares_the_final_buckets_where_no_row_expired(tmp_path):
    job = Job(tmp_path, policy="error")
    assert str(job.refresh(None, audit=True).started).endswith("audit: matches recomputation")


@pytest.mark.parametrize("unnamed", [False, True])
@pytest.mark.parametrize("late", ["PT1H", None])
def test_an_audit_still_finds_a_wrong_open_bucket(tmp_path, monkeypatch, late, unnamed):
    """Also over a record that can't say which buckets are final (`unnamed`), as one can after
    a sink of 0.11: the audit doesn't leave out every row there."""
    from sverify.incremental import IncrementalView

    job = Job(tmp_path, policy="error")
    job.delete(6)
    job.refresh()
    if unnamed:
        take = IncrementalView._take_retention

        def unsaid(self: Any, stored: Any, location: str) -> None:
            gone = dict.fromkeys(("expired", "final_through", "final_before"))
            record = {**stored.retention, **gone}
            take(self, replace(stored.contract, retention=record), location)

        monkeypatch.setattr(IncrementalView, "_take_retention", unsaid)
    finished = IncrementalView._finished_on

    def wrong(self: Any, new: Any) -> pa.Table:
        rows = finished(self, new)
        n = [7 if h.hour == 4 else n for h, n in zip(*rows.to_pydict().values(), strict=True)]
        return rows.set_column(1, "n", pa.array(n, rows.schema.field("n").type))

    monkeypatch.setattr(IncrementalView, "_finished_on", wrong)
    with pytest.raises(AuditError):
        job.refresh(late, audit=True)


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


@pytest.mark.parametrize("change", [{"late": WIDE}, {"ids": True}])
def test_a_node_computed_again_equals_a_new_one(tmp_path, change):
    """A running job keeps a row in its final bucket though a later one of its key set both
    aside (ruling 569). A node computed again sets them aside, as a new one does."""
    job = Job(tmp_path)
    job.add((6, 5))
    job.refresh()
    assert job.counts() == {0: 1, 1: 1, 4: 1}
    job.refresh(**change)
    aside = job.node.quarantined().to_pylist()
    assert sorted((r["id"], r["ts"].hour) for r in aside) == [(6, 0), (6, 5)]
    new = job.make(**change, out="-new")
    new.refresh(engine=job.engine)
    assert job.counts() == job.counts("-new") == {1: 1, 4: 1}


@pytest.mark.parametrize("policy", ["quarantine", "error"])
@pytest.mark.parametrize("late", ["PT1H", WIDE])
def test_a_renamed_bucket(tmp_path, policy, late):
    """The record can't tell a new name from other buckets, so a final one stops it."""
    job = Job(tmp_path, policy=policy)
    job.delete(6)
    for _ in range(2):
        with pytest.raises(SinkKept, match="Keep the buckets in hour"):
            job.refresh(late, name="h")
    assert job.counts() == {0: 1, 1: 1, 4: 1}
    job.refresh(late)
    assert job.counts() == {0: 1, 1: 1, 4: 1}


GONE = [{"name": "h"}, {"total": True}, {"name": "day", "unit": "D"}]
"""Queries without the bucket column."""


@pytest.mark.parametrize("policy", ["quarantine", "error"])
@pytest.mark.parametrize("late", [None, "PT1H"])
@pytest.mark.parametrize("change", GONE)
def test_a_query_without_the_bucket_column(tmp_path, policy, late, change):
    """Also with the bound gone: without the column, no rule can tell the final rows."""
    job = Job(tmp_path, policy=policy)
    job.delete(6)
    for _ in range(2):
        with pytest.raises(SinkKept, match="Keep the buckets in hour"):
            job.refresh(late, **change)
    assert job.counts() == {0: 1, 1: 1, 4: 1}


@pytest.mark.parametrize("late", [None, WIDE])
@pytest.mark.parametrize("change", GONE)
def test_a_query_without_the_bucket_column_where_none_is_final(tmp_path, late, change):
    job = Job(tmp_path)
    job.make(WIDE, out="-open").refresh(engine=job.engine)
    job.make(late, **change, out="-open").refresh(engine=job.engine)
    stored = DeltaTable(job.out + "-open").to_pyarrow_table()
    assert sorted(stored["n"].to_pylist()) == ([1, 1, 1] if change == {"name": "h"} else [3])


def test_two_sinks_at_different_records(tmp_path):
    """Each sink's own record says which of its buckets are final."""
    job = Job(tmp_path)
    job.make(out="-behind").refresh(engine=job.engine)
    job.add((9, 8))
    job.refresh()  # hours 4 and before are final here, and hours 0 and 1 in the other sink
    job.delete(6)
    job.delete(8)
    job.refresh(WIDE)
    assert job.counts() == {0: 1, 1: 1, 4: 1, 8: 1}
    job.make(WIDE, out="-behind").refresh(engine=job.engine)
    assert job.counts("-behind") == {0: 1, 1: 1, 8: 1}


@pytest.mark.parametrize("engine", ENGINES)
def test_a_node_without_a_bound_says_why_it_cant_go_on(tmp_path, engine):
    """Any new row has the node computed again after a restart, and hour 0 is gone from the
    source (#6693). The bound's return lets it go on."""
    job = Job(tmp_path, engine, "error")
    job.delete(6)
    job.refresh()
    job.add((9, 4.6))
    with pytest.raises(SinkKept, match=r"would delete or replace 1 row") as e:
        job.refresh(None)
    said = str(e.value)
    assert "only copy of the 1 row(s) that the sources deleted" in said
    assert "Put the `arrives_within` back" in said and "a change of its sources" not in said
    assert job.counts() == {0: 1, 1: 1, 4: 1}
    job.refresh()
    assert job.counts() == {0: 1, 1: 1, 4: 2}


def test_a_node_without_a_bound_goes_on_until_a_final_row_expires(tmp_path):
    """Nothing expired before, so the delete is what stops it."""
    job = Job(tmp_path, policy="error")
    job.add((9, 4.6))
    job.refresh(None)
    assert job.counts() == {0: 1, 1: 1, 4: 2}
    job.delete(6)
    with pytest.raises(SinkKept, match="the sink may have the only copy") as e:
        job.refresh(None)
    assert "Go back to a node that drops its final buckets" in str(e.value)
    assert job.counts() == {0: 1, 1: 1, 4: 2}
