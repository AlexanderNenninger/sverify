"""A job over a table whose old files a vacuum removed, under `arrives_within` (#5812): the
rows that survive aren't arrivals, and a late row still is one."""

from datetime import datetime, timedelta
from typing import Any

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import PreconditionError
from sverify.io import DeltaSink, DeltaSource

START = datetime(2026, 1, 1)


class Lake:
    """Rows by their hour, and a node that counts them. `feed`: the table says what changed."""

    def __init__(self, path: Any, engine: str, feed: bool = True):
        self.source, self.out, self.engine = str(path / "s"), str(path / "out"), engine
        self.config = {"delta.enableChangeDataFeed": "true"} if feed else None

    def put(self, *hours: int) -> None:
        ts = pa.array([START + timedelta(hours=h) for h in hours], pa.timestamp("us"))
        rows = pa.table({"ts": ts})
        write_deltalake(self.source, rows, mode="append", configuration=self.config)

    def delete(self, hour: int) -> None:
        DeltaTable(self.source).delete(f"ts = '{START + timedelta(hours=hour)}'")

    def vacuum(self) -> None:
        DeltaTable(self.source).optimize.compact()
        gone = DeltaTable(self.source).vacuum(0, dry_run=False, enforce_retention_duration=False)
        assert gone

    def job(self) -> Any:
        @sv.transform(requires={"s": [sv.arrives_within("ts", timedelta(hours=2))]})
        def hourly(s):
            return s.group_by(s.ts.truncate("h").name("hour")).aggregate(n=s.count())

        return hourly(DeltaSource(self.source, name="s")).write(DeltaSink(self.out))

    def started(self) -> Any:
        """A job that has read 0:00, 1:00 and 5:00: the buckets before 3:00 are final."""
        self.put(0, 1)
        self.put(5)
        node = self.job()
        node.refresh(engine=self.engine)
        assert self.rows() == [(0, 1), (1, 1), (5, 1)]
        return node

    def rows(self) -> list[tuple[int, int]]:
        table = DeltaTable(self.out).to_pyarrow_table()
        return sorted((r["hour"].hour, r["n"]) for r in table.to_pylist())


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("how", ["running", "audited", "restarted"])
def test_the_rows_that_survive_a_vacuum_are_not_late(tmp_path, how: str, engine: str) -> None:
    lake = Lake(tmp_path, engine)
    node = lake.started()
    want = [(0, 1), (1, 1), (5, 1)]
    for hour in (6, 7):
        lake.vacuum()
        lake.put(hour)
        want.append((hour, 1))
        node = lake.job() if how == "restarted" else node
        node.refresh(engine=engine, audit=how == "audited")
        assert lake.rows() == want


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_vacuum_alone_changes_nothing(tmp_path, engine: str) -> None:
    lake = Lake(tmp_path, engine)
    node = lake.started()
    lake.vacuum()
    node.refresh(engine=engine)
    assert lake.rows() == [(0, 1), (1, 1), (5, 1)]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("vacuumed", [False, True], ids=["files kept", "vacuumed"])
@pytest.mark.parametrize("late", [1, 2], ids=["in a stored bucket", "in a new one"])
def test_a_late_row_is_refused_with_and_without_a_vacuum(
    tmp_path, late: int, vacuumed: bool, engine: str
) -> None:
    lake = Lake(tmp_path, engine)
    node = lake.started()
    lake.put(late, 6)
    if vacuumed:
        lake.vacuum()
    for _again in range(2):
        with pytest.raises(PreconditionError, match=r"1 inserted row\(s\) of s violate arrives"):
            node.refresh(engine=engine)
        assert lake.rows() == [(0, 1), (1, 1), (5, 1)]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("vacuumed", [False, True], ids=["files kept", "vacuumed"])
def test_an_expired_row_keeps_its_final_bucket(tmp_path, vacuumed: bool, engine: str) -> None:
    lake = Lake(tmp_path, engine)
    node = lake.started()
    lake.delete(0)
    lake.put(6)
    if vacuumed:
        lake.vacuum()
    node.refresh(engine=engine)
    assert lake.rows() == [(0, 1), (1, 1), (5, 1), (6, 1)]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_source_that_cannot_say_what_changed(tmp_path, engine: str) -> None:
    """Without a change feed an old row looks like a late one. The job says so and stops; a
    new one starts from the rows that the source has now."""
    lake = Lake(tmp_path, engine, feed=False)
    node = lake.started()
    lake.vacuum()
    lake.put(6)
    for _again in range(2):
        with pytest.raises(PreconditionError, match=r"2 row\(s\) of s .* may be old rows or late"):
            node.refresh(engine=engine)
        assert lake.rows() == [(0, 1), (1, 1), (5, 1)]
    lake.job().refresh(engine=engine)
    assert lake.rows() == [(0, 1), (1, 1), (5, 1), (6, 1)]
