"""The change between two versions of a Delta table, from the files that only one of them has,
is the difference of the two snapshots (ruling 694)."""

import json
import random
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import SinkKept
from sverify.io import DeltaSink, DeltaSource
from sverify.io._source import SourceBatch
from sverify.io.delta import _changed_since, _history
from test_delta_vectors import delete_by_vector

HIVE_NULL = "__HIVE_DEFAULT_PARTITION__"
NAN = float("nan")
TABLE = pa.schema([("k", pa.int64()), ("x", pa.float64()), ("p", pa.string())])


def bag(table: Any) -> Counter[str]:
    return Counter(map(repr, pa.table(table).to_pylist()))


def vacuum(uri: str) -> None:
    DeltaTable(uri).vacuum(0, dry_run=False, enforce_retention_duration=False)


def assert_right(source: DeltaSource, since: int, before: Counter[str]) -> SourceBatch:
    """`source.changes` takes the rows `before` to those of the table now."""
    batch = source.changes(since)
    now = bag(source.snapshot().table)
    if batch.changes is None:
        assert batch.snapshot is None or bag(batch.snapshot) == now
        return batch
    have = before + bag(batch.changes.inserts)
    have.subtract(bag(batch.changes.deletes))
    assert {row: n for row, n in have.items() if n} == now
    return batch


class Lake:
    """A Delta table that random commits change."""

    #: The steps after which the files can't always be read apart.
    WHOLE = ("column", "type", "vacuum")

    def __init__(self, uri: str, seed: int):
        self.uri, self.draw = uri, random.Random(seed)
        by = self.draw.choice([None, ["p"], ["k", "p"]])
        write_deltalake(uri, self.rows(5), partition_by=by)
        self.by = by

    def rows(self, n: int) -> pa.Table:
        draw = self.draw
        values = [
            (draw.randrange(4), draw.choice([1.5, NAN, None]), draw.choice(["", None, "a", "b c"]))
            for _ in range(n)
        ]
        return pa.Table.from_pylist([dict(zip(TABLE.names, v, strict=True)) for v in values], TABLE)

    def step(self, name: str) -> None:
        uri, dt, draw = self.uri, DeltaTable(self.uri), self.draw
        if name == "append":
            write_deltalake(uri, self.rows(3), mode="append", schema_mode="merge")
        elif name == "overwrite":
            write_deltalake(uri, self.rows(3), mode="overwrite", schema_mode="overwrite")
        elif name == "update":
            dt.update(predicate="k = 2", updates={"k": "1"})
        elif name == "merge":
            source = pa.table({"k": [1, 3]})
            merged = dt.merge(source, "t.k = s.k", source_alias="s", target_alias="t")
            merged.when_matched_update({"x": "0.5"}).execute()
        elif name == "delete":
            dt.delete(draw.choice(["k = 1", "p = 'a'", "x is null"]))
        elif name == "compact":
            dt.optimize.compact()
        elif name == "restore":
            dt.restore(draw.randrange(dt.version() + 1))
        elif name == "vacuum":
            vacuum(uri)
        elif name == "column":
            more = self.rows(2).append_column(f"c{dt.version()}", pa.array([1, 2]))
            write_deltalake(uri, more, mode="append", schema_mode="merge")
        elif name == "type":
            rows = self.rows(2)
            rows = rows.set_column(1, "x", rows["x"].cast(pa.string()))
            write_deltalake(uri, rows, mode="overwrite", schema_mode="overwrite")


STEPS = ["append", "overwrite", "update", "merge", "delete", "compact", "restore"]


@pytest.mark.parametrize("seed", range(40))
def test_random_commits(tmp_path, seed: int) -> None:
    lake = Lake(str(tmp_path / "t"), seed)
    source = DeltaSource(lake.uri, where=lake.draw.choice([None, None, "k > 0"]))
    names = STEPS + list(Lake.WHOLE) * (seed % 2)
    for _round in range(4):
        since = source.latest()
        before, done = bag(source.snapshot().table), []
        for _commit in range(lake.draw.randrange(1, 4)):
            done.append(lake.draw.choice(names))
            try:
                lake.step(done[-1])
            except Exception:  # delta-rs refuses, such as a restore of vacuumed files
                done[-1] += " refused"
        batch = assert_right(source, since, before)
        if source.latest() > since and not seed % 2:
            assert batch.changes is not None, (done, batch.fallback)


def test_a_change_of_the_columns_reads_the_whole_table(tmp_path) -> None:
    lake = Lake(str(tmp_path / "t"), 0)
    for name in ("column", "type"):
        source = DeltaSource(lake.uri)
        since, before = source.latest(), bag(source.snapshot().table)
        lake.step(name)
        batch = assert_right(source, since, before)
        assert batch.changes is None and "columns changed" in str(batch.fallback)


def test_deletion_vectors_and_a_mapping_read_the_whole_table(tmp_path) -> None:
    uri = str(tmp_path / "t")
    write_deltalake(uri, pa.table({"k": [1, 2, 3]}))
    source = DeltaSource(uri)
    before = bag(source.snapshot().table)
    delete_by_vector(Path(uri), "k", 2)
    batch = assert_right(source, 0, before)
    assert batch.changes is None and "only be read together" in str(batch.fallback)
    mapped = str(tmp_path / "mapped")
    rows = pa.table({"k": [1]})
    write_deltalake(mapped, rows, configuration={"delta.columnMapping.mode": "name"})
    source = DeltaSource(mapped)
    before = bag(source.snapshot().table)
    write_deltalake(mapped, rows, mode="append")
    batch = assert_right(source, 0, before)
    assert batch.changes is None and "only be read together" in str(batch.fallback)


def test_a_path_that_comes_back_with_other_rows(tmp_path) -> None:
    """A file is the same by its whole entry, not by its path."""
    uri, log = str(tmp_path / "t"), tmp_path / "t" / "_delta_log"
    write_deltalake(uri, pa.table({"k": [1]}))
    write_deltalake(uri, pa.table({"k": [2, 2]}), mode="append")
    source = DeltaSource(uri)
    assert sorted(source.snapshot().table["k"].to_pylist()) == [1, 2, 2]
    one, two = (
        next(json.loads(x)["add"] for x in entry.read_text().splitlines() if '"add"' in x)
        for entry in sorted(log.glob("*.json"))
    )
    (tmp_path / "t" / one["path"]).write_bytes((tmp_path / "t" / two["path"]).read_bytes())
    for version, action in (
        (2, {"remove": {"path": one["path"], "deletionTimestamp": 0, "dataChange": True}}),
        (3, {"add": two | {"path": one["path"]}}),
    ):
        (log / f"{version:020d}.json").write_text(json.dumps(action) + "\n")
    batch = source.changes(1)
    assert batch.snapshot is not None and "used again" in str(batch.fallback)
    assert pa.table(batch.snapshot)["k"].to_pylist() == [2, 2, 2, 2]


# -- a compaction whose old files a vacuum removed ------------------------------


def _partitioned(uri: str, *values: str | None, **settings: str) -> None:
    for i, p in enumerate(values):
        rows = pa.table({"k": [i], "p": pa.array([p], pa.string())})
        write_deltalake(uri, rows, partition_by=["p"], mode="append", configuration=settings)


def _why(uri: str, since: int) -> str | None:
    dt = DeltaTable(uri)
    later = [c for c in _history(dt) if c["version"] > since]
    return _changed_since(dt, since, later, lambda v: DeltaTable(uri, version=v))


def test_a_compaction_changes_nothing(tmp_path) -> None:
    """By its files while they are there, and by the log once they are gone (F3, G1)."""
    uri, values = str(tmp_path / "t"), ("a b", "a b", None, None, "", "é", "é")
    _partitioned(uri, *values)
    source, since = DeltaSource(uri, name="t"), len(values) - 1
    before = bag(source.snapshot().table)
    DeltaTable(uri).optimize.compact()
    batch = assert_right(source, since, before)
    assert batch.changes is not None
    assert bag(batch.changes.inserts) == bag(batch.changes.deletes) != Counter()
    vacuum(uri)
    batch = assert_right(source, since, before)
    assert batch.changes is not None and batch.assumes is not None
    assert f"v{since}→v{batch.end} trusted to have only rearranged rows" in batch.assumes
    assert _why(uri, since) is None


@pytest.mark.parametrize("vacuumed", [False, True])
def test_a_compaction_that_merges_two_partitions(tmp_path, vacuumed: bool) -> None:
    """delta-rs takes this text and NULL for one partition when it compacts (DL-13)."""
    uri = str(tmp_path / "t")
    _partitioned(uri, HIVE_NULL, HIVE_NULL, None)
    source = DeltaSource(uri, name="t")
    before = bag(source.snapshot().table)
    assert before[repr({"k": 0, "p": HIVE_NULL})] == 1
    DeltaTable(uri).optimize.compact()
    if vacuumed:
        vacuum(uri)
    batch = assert_right(source, 2, before)
    assert (batch.changes is None) == vacuumed
    assert not vacuumed or "v3 (OPTIMIZE) may have changed rows" in str(batch.fallback)
    assert "other numbers of rows by partition" in str(_why(uri, 2))


def without_counts(uri: str) -> None:
    """Take the statistics out of the files that the last commit added."""
    entry = max((Path(uri) / "_delta_log").glob("*.json"))
    actions = [json.loads(x) for x in entry.read_text().splitlines()]
    for add in (a["add"] for a in actions if "add" in a):
        add["stats"] = None
    entry.write_text("\n".join(map(json.dumps, actions)) + "\n")


def test_a_compaction_without_record_counts_is_not_trusted(tmp_path) -> None:
    uri = str(tmp_path / "t")
    _partitioned(uri, "a", "a")
    DeltaTable(uri).optimize.compact()
    assert _why(uri, 1) is None
    without_counts(uri)
    assert "other numbers of rows by partition" in str(_why(uri, 1))


@pytest.mark.parametrize("counted", [True, False])
@pytest.mark.parametrize("final", [False, True])
def test_a_sink_that_another_writer_compacted(tmp_path, counted: bool, final: bool) -> None:
    """Without the numbers of rows, a restarted job computes its node again, or stops where
    the sink has final buckets, which the source may not have any more."""
    uri, out = str(tmp_path / "t"), str(tmp_path / "out")

    def put(*hours: int) -> None:
        ts = [datetime(2026, 1, 1) + timedelta(hours=h) for h in hours]
        write_deltalake(uri, pa.table({"ts": pa.array(ts, pa.timestamp("us"))}), mode="append")

    def started() -> Any:
        late = {"t": [sv.arrives_within("ts", timedelta(hours=2))]} if final else {}

        @sv.transform(requires=late)
        def hourly(t: Any) -> Any:
            return t.group_by(hour=t.ts.truncate("h")).aggregate(n=t.count())

        return hourly(DeltaSource(uri, name="t")).write(DeltaSink(out))

    put(0, 1)
    for hour in (5, 9):
        put(hour)
        started().refresh(engine="duckdb")
    DeltaTable(out).optimize.compact()
    if not counted:
        without_counts(out)
    held = bag(DeltaTable(out).to_pyarrow_table())
    if final and not counted:
        with pytest.raises(SinkKept, match="another writer changed its rows"):
            started().refresh(engine="duckdb")
    else:
        report = str(started().refresh(engine="duckdb"))
        assert ("resumed from" if counted else "another writer changed the table") in report
    assert bag(DeltaTable(out).to_pyarrow_table()) == held


# -- what a node makes of it ------------------------------------------------------


@sv.transform()
def by_group(t: Any) -> Any:
    return t.group_by("p").aggregate(n=t.count(), total=t.k.sum())


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_node_over_a_nodes_sink_keeps_its_delta_plan(tmp_path, engine: Any) -> None:
    uri, middle = str(tmp_path / "t"), str(tmp_path / "middle")
    write_deltalake(uri, pa.table({"k": [1, 2, 3], "p": ["a", "b", None]}))
    first = DeltaSource(uri, name="t").pipe(lambda t: t.select("k", "p")).write(DeltaSink(middle))
    second = by_group(first).write(DeltaSink(str(tmp_path / "out")))
    second.refresh(engine=engine)
    steps: list[Callable[[], Any]] = [
        lambda: DeltaTable(uri).update(predicate="k = 2", updates={"p": "'a'"}),
        lambda: DeltaTable(uri).delete("k = 1"),
        lambda: write_deltalake(uri, pa.table({"k": [4], "p": ["b"]}), mode="append"),
    ]
    for step in steps:
        step()
        assert "snapshot v" in str(second.refresh(engine=engine, audit=True))
    # The same rows in fewer files.
    DeltaTable(middle).optimize.compact()
    files = DeltaTable(str(tmp_path / "out")).file_uris()
    second.refresh(engine=engine)
    assert DeltaTable(str(tmp_path / "out")).file_uris() == files
    rows = {r["p"]: (r["n"], r["total"]) for r in second.to_arrow().to_pylist()}
    assert rows == {"a": (1, 2), "b": (1, 4), None: (1, 3)}
