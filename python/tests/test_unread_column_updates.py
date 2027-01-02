"""An update of a column that no view and no condition reads is neither late nor an expiry
(#6660; ruling 666, amendments A and B)."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED
from sverify.errors import PreconditionError

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from sverify.incremental import Pipeline  # noqa: E402
from sverify.io import DeltaSink, DeltaSource  # noqa: E402

DAY = datetime(2026, 1, 1)
Row = tuple[int, float, int, str]


def rows(*given: Row) -> pa.Table:
    """Rows of (id, hour, v, note). No view and no condition reads `note`."""
    ids, hours, vs, notes = zip(*given, strict=True)
    return pa.table(
        {
            "id": pa.array(ids, pa.int64()),
            "ts": pa.array([DAY + timedelta(hours=h) for h in hours], pa.timestamp("us")),
            "v": pa.array(vs, pa.int64()),
            "note": pa.array(notes, pa.string()),
        }
    )


class Job:
    """Sums of `v` by hour over a Delta table; with `restart`, each refresh is a new job."""

    def __init__(
        self, root: Path, *given: Row, policy: Any = "quarantine", restart: bool = False,
        feed: bool = True, engine: str = "duckdb",
    ):  # fmt: skip
        self.src, self.out = str(root / "in"), str(root / "out")
        self.policy, self.restart, self.engine = policy, restart, engine
        self.node: Any = None
        how = {"delta.enableChangeDataFeed": "true"} if feed else {}
        write_deltalake(self.src, rows(*given), configuration=how)
        self.refresh()

    def make(self) -> Any:
        requires = {"t": [sv.unique("id"), sv.arrives_within("ts", "PT1H"), sv.max_rows(100)]}

        @sv.transform(requires=requires, on_violation=self.policy)
        def hourly(t: Any) -> Any:
            return t.group_by(hour=t.ts.truncate("h")).aggregate(n=t.count(), v=t.v.sum())

        return DeltaSource(self.src, name="t").pipe(hourly).write(DeltaSink(self.out))

    def refresh(self) -> Any:
        if self.node is None or self.restart:
            self.node = self.make()
        return self.node.refresh(engine=self.engine)

    def add(self, *given: Row) -> Any:
        write_deltalake(self.src, rows(*given), mode="append")
        return self.refresh()

    def update(self, where: str, **to: str) -> Any:
        """Sets columns to SQL expressions, and refreshes."""
        DeltaTable(self.src).update(predicate=where, updates=to)
        return self.refresh()

    def replace(self, *given: Row) -> Any:
        """Writes the whole table anew in one commit, and refreshes."""
        write_deltalake(self.src, rows(*given), mode="overwrite")
        return self.refresh()

    def sums(self) -> dict[int, tuple[int, int]]:
        stored = DeltaTable(self.out).to_pyarrow_table().to_pylist()
        assert len({r["hour"] for r in stored}) == len(stored)
        return {r["hour"].hour: (r["n"], r["v"]) for r in stored}

    def expired(self) -> int:
        return self.node.sink.contract().retention["expired"]


def went_on(done: Any) -> Any:
    """The refresh's quarantine, if the source sets rows aside."""
    assert not done.nodes[0].held, str(done)
    return done.nodes[0].quarantine[-1] if done.nodes[0].quarantine else None


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("feed", [False, True])
@pytest.mark.parametrize("policy", ["error", "quarantine", "hold"])
def test_a_backfill_of_an_unread_column_stops_no_job(tmp_path, engine, restart, feed, policy):
    job = Job(
        tmp_path, (1, 0, 10, "a"), policy=policy, restart=restart, feed=feed, engine=engine
    )  # fmt: skip
    went_on(job.add((2, 4, 20, "a")))  # hour 0 is final
    for i in range(3):
        went_on(job.update("id = 1", note=f"'b{i}'"))
        assert job.sums()[0] == (1, 10) and job.expired() == 0
        went_on(job.add((3 + i, 5 + i, 1, "a")))
    went_on(job.update("true", note="'c'"))  # every row, final and open
    assert job.sums() == {0: (1, 10), 4: (1, 20), 5: (1, 1), 6: (1, 1), 7: (1, 1)}
    assert job.expired() == 0


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("policy", ["error", "quarantine"])
@pytest.mark.parametrize(
    "to", [{"v": "11"}, {"id": "9"}, {"ts": "ts + INTERVAL '30 minutes'"}], ids=["v", "id", "ts"]
)
def test_an_update_that_also_changes_a_read_column_is_late(tmp_path, engine, policy, to):
    job = Job(tmp_path, (1, 0, 10, "a"), (3, 0, 30, "a"), policy=policy, engine=engine)
    job.add((2, 4, 20, "a"))
    before = job.sums()
    DeltaTable(job.src).update(predicate="id = 3", updates={"note": "'b'"})
    if policy == "error":
        with pytest.raises(PreconditionError, match=r"1 inserted row\(s\) .* arrives_within") as e:
            job.update("id = 1", note="'b'", **to)
        # Every column of the late row, and not the row in which `note` alone changed.
        assert e.value.rows is not None
        (row,) = e.value.rows.to_pylist()
        assert row["note"] == "b" and row["id"] != 3
    else:
        assert "1 inserted row(s)" in str(job.update("id = 1", note="'b'", **to).nodes[0].held)
    assert job.sums() == before


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("restart", [False, True])
def test_a_copy_that_differs_after_the_update_moves_the_row_out(tmp_path, engine, restart):
    """A key with two equal rows is on one row; after the update it is on two, and both
    are set aside. The final bucket stays, and the report counts the move."""
    twice, later = (1, 0, 10, "a"), (2, 4, 20, "a")
    job = Job(tmp_path, twice, twice, restart=restart, engine=engine)
    went_on(job.add(later))
    q = went_on(job.replace(twice, (1, 0, 10, "b"), later))
    assert (q.retracted, q.retracted_final, q.total) == (1, 1, 2)
    assert job.sums() == {0: (1, 10), 4: (1, 20)} and job.expired() == 0
    went_on(job.add((3, 5, 1, "a")))
    assert job.sums() == {0: (1, 10), 4: (1, 20), 5: (1, 1)}


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("restart", [False, True])
def test_both_copies_of_a_final_row_updated_to_differ_are_no_expiry(tmp_path, engine, restart):
    """The row kept is gone, and both of its new forms are set aside."""
    twice, later = (1, 0, 10, "a"), (2, 4, 20, "a")
    job = Job(tmp_path, twice, twice, restart=restart, engine=engine)
    went_on(job.add(later))
    q = went_on(job.replace((1, 0, 10, "b"), (1, 0, 10, "c"), later))
    assert (q.total, q.retracted_final) == (2, 1)
    assert job.sums() == {0: (1, 10), 4: (1, 20)} and job.expired() == 0


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("restart", [False, True])
def test_rows_that_the_update_makes_equal_are_released_and_not_late(tmp_path, engine, restart):
    """Two rows of a key, set aside, become equal, and one is released: the final bucket
    stays as it is."""
    later, new = (2, 4, 20, "a"), (1, 0, 10, "c")
    job = Job(tmp_path, (1, 0, 10, "a"), (1, 0, 10, "b"), restart=restart, engine=engine)
    went_on(job.add(later))
    assert job.sums() == {4: (1, 20)}
    q = went_on(job.replace(new, new, later))
    assert (q.total, q.released_final) == (1, 1)  # the other copy stays set aside
    assert job.sums() == {4: (1, 20)} and job.expired() == 0


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_one_row_in_place_of_two_set_aside_is_one_expiry(tmp_path, engine):
    """The source has one row fewer of the final bucket, so one counts as expired (F569)."""
    later = (2, 4, 20, "a")
    job = Job(tmp_path, (1, 0, 10, "a"), (1, 0, 10, "b"), engine=engine)
    went_on(job.add(later))
    q = went_on(job.replace((1, 0, 10, "c"), later))
    assert (q.total, q.released_final) == (0, 1)
    assert job.sums() == {4: (1, 20)} and job.expired() == 1


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("restart", [False, True])
def test_a_row_set_aside_takes_its_new_form(tmp_path, engine, restart):
    job = Job(tmp_path, (1, 0, 10, "a"), (1, 0, 11, "a"), restart=restart, engine=engine)
    went_on(job.add((2, 4, 20, "a")))
    q = went_on(job.update("v = 11", note="'b'"))
    assert (q.total, q.retracted_final, q.released_final) == (2, 0, 0)
    aside = job.node.quarantined("t").to_pylist()
    assert sorted((r["v"], r["note"]) for r in aside) == [(10, "a"), (11, "b")]
    assert job.sums() == {4: (1, 20)} and job.expired() == 0


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("policy", ["error", "quarantine"])
def test_a_deleted_row_is_still_an_expiry(tmp_path, engine, policy):
    """Also in a batch that updates an unread column of another final row."""
    job = Job(tmp_path, (1, 0, 10, "a"), (3, 0, 30, "a"), policy=policy, engine=engine)
    job.add((2, 4, 20, "a"))
    DeltaTable(job.src).delete("id = 3")
    went_on(job.update("id = 1", note="'b'"))
    assert job.sums() == {0: (2, 40), 4: (1, 20)} and job.expired() == 1


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("reads", [False, True])
def test_a_column_that_any_view_reads_counts(tmp_path, engine, reads):
    """Two views of one source: what either of them reads decides."""
    write_deltalake(str(tmp_path / "in"), rows((1, 0, 10, "a"), (2, 4, 20, "a")))
    pipe = Pipeline(sv.connect(), engine=engine)
    t = pipe.source("t", DeltaSource(str(tmp_path / "in")))

    @sv.transform(requires={"t": [sv.arrives_within("ts", "PT1H")]})
    def hourly(t: Any) -> Any:
        return t.group_by(hour=t.ts.truncate("h")).aggregate(n=t.count())

    pipe.view("hourly", hourly(t))
    pipe.view("last", t.select("id", "note" if reads else "v"))
    DeltaTable(str(tmp_path / "in")).update(predicate="id = 1", updates={"note": "'b'"})
    if reads:
        with pytest.raises(PreconditionError, match=r"1 inserted row\(s\)"):
            pipe.refresh()
    else:
        pipe.refresh()
