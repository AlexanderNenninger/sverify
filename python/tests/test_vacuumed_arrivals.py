"""A job over a table whose old files a vacuum removed, under `arrives_within` (#5812): the
rows that survive aren't arrivals, and a late row still is one."""

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import PreconditionError, SinkKept
from sverify.io import DeltaSink, DeltaSource
from sverify.io.delta import _may_change

START = datetime(2026, 1, 1)


class Lake:
    """Rows by their hour, and a node that counts them. `feed`: the table says what changed."""

    def __init__(self, path: Any, engine: str, feed: bool = True):
        self.source, self.out, self.engine = str(path / "s"), str(path / "out"), engine
        self.config = {"delta.enableChangeDataFeed": "true"} if feed else None

    def put(self, *hours: int | None) -> None:
        times = [None if h is None else START + timedelta(hours=h) for h in hours]
        ts = pa.array(times, pa.timestamp("us"))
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
        done = node.refresh(engine=engine, audit=audit)
        assert re.search("requires s: .* trusted as coming from Delta CDF", str(done))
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
@pytest.mark.parametrize("audit", [False, True], ids=["", "audited"])
@pytest.mark.parametrize("feed", [False, True], ids=["no feed", "the feed's files gone"])
def test_the_log_shows_that_no_row_added_is_late(
    tmp_path, feed: bool, audit: bool, engine: str
) -> None:
    lake = Lake(tmp_path, engine, feed)
    node = lake.started()
    lake.put(6)
    lake.put(3, 7)
    lake.vacuum()
    done = node.refresh(engine=engine, audit=audit)
    assert "trusted to be after it" in str(done)
    record: Any = DeltaSink(lake.out).contract()
    assert record.retention["expired"] is None  # unknown
    want = [(0, 1), (1, 1), (3, 1), (5, 1), (6, 1), (7, 1)]
    assert lake.rows() == want
    lake.vacuum()  # nothing added at all
    node.refresh(engine=engine, audit=audit)
    assert lake.rows() == want
    # What the source expired since the last read isn't known: a job starts from this
    # sink, and the same rows are a fresh one's.
    lake.job().refresh(engine=engine)
    lake.out += "2"
    lake.job().refresh(engine=engine)
    assert lake.rows() == want


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("late", ["1:00", "a NULL", "a deleted row"])
@pytest.mark.parametrize("feed", [False, True], ids=["no feed", "the feed's files gone"])
def test_a_source_that_cannot_say_what_changed(
    tmp_path, feed: bool, late: str, engine: str
) -> None:
    """An old row looks like a late one. The job says so and stops, and so does a new one, since
    its sink may have the only copy of the final buckets. A new sink goes on."""
    lake = Lake(tmp_path, engine, feed)
    node = lake.started()
    if late == "a deleted row":
        lake.delete(0)
    lake.put(*{"1:00": [1], "a NULL": [None]}.get(late, []), 6)
    lake.vacuum()
    match = "is NULL" if late == "a NULL" else "row.s. of s .* may be old rows"
    for _again in range(2):
        with pytest.raises(PreconditionError, match=match):
            node.refresh(engine=engine)
        assert lake.rows() == [(0, 1), (1, 1), (5, 1)]
    if late == "a NULL":
        return
    with pytest.raises(SinkKept):
        lake.job().refresh(engine=engine)
    assert lake.rows() == [(0, 1), (1, 1), (5, 1)]
    lake.out += "2"
    lake.job().refresh(engine=engine)
    first = [(1, 1)] if late == "a deleted row" else [(0, 1), (1, 2)]
    assert lake.rows() == [*first, (5, 1), (6, 1)]


# -- the log's bound of the rows added (`DeltaSource._added_from`, ruling 637) --


def bound(lake: Lake, since: int, table_id: str | None = None) -> Any:
    dt = DeltaTable(lake.source)
    source = DeltaSource(lake.source, name="s")
    return source._added_from(since, dt.version(), table_id or str(dt.metadata().id), ["ts"])


def edited(lake: Lake, change: Any) -> None:
    """Rewrite the actions of the log's last commit."""
    last = max((Path(lake.source) / "_delta_log").glob("*.json"))
    actions = [json.loads(line) for line in last.read_text().splitlines()]
    last.write_text("\n".join(json.dumps(a) for a in change(actions)) + "\n")


@pytest.fixture
def lake(tmp_path) -> Lake:
    lake = Lake(tmp_path, "duckdb", feed=False)
    lake.put(0, 5)
    return lake


def test_the_bound_is_the_smallest_time_added(lake) -> None:
    assert bound(lake, 0) == {}
    lake.put(6, 9)
    lake.put(7)
    lake.vacuum()
    assert bound(lake, 0) == {"ts": START + timedelta(hours=6)}
    assert bound(lake, 1) == {"ts": START + timedelta(hours=7)}
    assert bound(lake, 2) == {}  # the compaction's own file adds no row


@pytest.mark.parametrize("off", [-1, 1])
@pytest.mark.parametrize("year", [1960, 2026])
def test_the_bound_is_never_above_the_smallest_time(lake, year: int, off: int) -> None:
    """Delta keeps milliseconds, and rounds down (ruling 637, C3)."""
    mark = datetime(year, 1, 1, 3)
    at = mark + timedelta(microseconds=off)
    rows = pa.table({"ts": pa.array([at, at], pa.timestamp("us"))})
    write_deltalake(lake.source, rows, mode="append")
    low = bound(lake, 0)["ts"]
    assert low <= at
    assert (low >= mark) == (off > 0)


def without_stats(actions):
    return [{"add": {**a["add"], "stats": None}} if "add" in a else a for a in actions]


@pytest.mark.parametrize(
    "change", [without_stats, lambda actions: [*actions, {"later": {}}]], ids=["no stats", "a kind"]
)
def test_a_commit_that_cannot_be_judged_gives_no_bound(lake, change) -> None:
    lake.put(6)
    edited(lake, change)
    assert bound(lake, 0) is None


def test_a_missing_flag_is_a_change() -> None:
    actions = [{"add": {}}, {"remove": {"dataChange": True}}, {"cdc": {"dataChange": False}}]
    changing = _may_change({"actions": [*actions, {"add": {"dataChange": False}}, {"txn": {}}]})
    assert [kind for kind, _action in changing] == ["add", "remove"]


def test_a_null_a_delete_a_lost_entry_or_another_table_gives_no_bound(lake) -> None:
    lake.put(6)
    assert bound(lake, 0, "another") is None
    lake.put(None, 7)
    assert bound(lake, 0) is None
    lake.delete(7)
    assert bound(lake, 2) is None
    lake.put(8)
    DeltaTable(lake.source).create_checkpoint()
    assert bound(lake, 3) is not None
    (Path(lake.source) / "_delta_log" / f"{3:020d}.json").unlink()
    assert bound(lake, 2) is None


def test_a_partitioned_table_and_a_new_column(tmp_path) -> None:
    lake = Lake(tmp_path, "duckdb", feed=False)

    def put(h: int, **more: Any) -> None:
        ts = pa.array([START + timedelta(hours=h)], pa.timestamp("us"))
        rows = pa.table({"ts": ts, "p": ["a b/ü%"], **more})
        write_deltalake(lake.source, rows, mode="append", partition_by=["p"], schema_mode="merge")

    put(0)
    put(6)
    assert bound(lake, 0) == {"ts": START + timedelta(hours=6)}
    put(7, note=["x"])
    assert bound(lake, 1) is None  # the columns changed
    assert bound(lake, 2) == {}
