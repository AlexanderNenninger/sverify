"""A job over a table whose old files a vacuum removed, under `arrives_within` (#5812): the
rows that survive aren't arrivals, and a late row still is one."""

from datetime import datetime, timedelta
from typing import Any

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import PreconditionError, SinkKept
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
@pytest.mark.parametrize("audit", [False, True], ids=["", "audited"])
def test_the_rows_that_survive_a_vacuum_are_not_late(tmp_path, audit: bool, engine: str) -> None:
    """A running job stores what one that starts from its sink then finds."""
    lake = Lake(tmp_path, engine)
    node = lake.started()
    want = [(0, 1), (1, 1), (5, 1)]
    for hour in (6, 7):
        lake.vacuum()
        lake.put(hour)
        want.append((hour, 1))
        node.refresh(engine=engine, audit=audit)
        assert lake.rows() == want
    restarted = lake.job()
    for hour in (7, 8):
        lake.put(hour)
        restarted.refresh(engine=engine, audit=audit)
    assert lake.rows() == [*want[:-1], (7, 2), (8, 1)]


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
    if vacuumed:
        lake.vacuum()
    lake.put(late, 6)
    for _again in range(2):
        with pytest.raises(PreconditionError, match=r"1 inserted row\(s\) of s violate arrives"):
            node.refresh(engine=engine)
        assert lake.rows() == [(0, 1), (1, 1), (5, 1)]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("vacuumed", [False, True], ids=["files kept", "vacuumed"])
def test_an_expired_row_keeps_its_final_bucket(tmp_path, vacuumed: bool, engine: str) -> None:
    lake = Lake(tmp_path, engine)
    node = lake.started()
    if vacuumed:
        lake.vacuum()
    lake.delete(0)
    lake.put(6)
    node.refresh(engine=engine)
    assert lake.rows() == [(0, 1), (1, 1), (5, 1), (6, 1)]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("late", [False, True], ids=["none late", "one late"])
@pytest.mark.parametrize("feed", [False, True], ids=["no feed", "the feed's files gone"])
def test_a_source_that_cannot_say_what_changed(
    tmp_path, feed: bool, late: bool, engine: str
) -> None:
    """An old row looks like a late one. The job says so and stops, and so does a new one, since
    its sink may have the only copy of the final buckets. A new sink goes on."""
    lake = Lake(tmp_path, engine, feed)
    node = lake.started()
    lake.put(*[1] * late, 6)
    lake.vacuum()
    for _again in range(2):
        with pytest.raises(
            PreconditionError, match=rf"{2 + late} row\(s\) of s .* may be old rows"
        ):
            node.refresh(engine=engine)
        assert lake.rows() == [(0, 1), (1, 1), (5, 1)]
    with pytest.raises(SinkKept):
        lake.job().refresh(engine=engine)
    assert lake.rows() == [(0, 1), (1, 1), (5, 1)]
    lake.out += "2"
    lake.job().refresh(engine=engine)
    assert lake.rows() == [(0, 1), (1, 1 + late), (5, 1), (6, 1)]
