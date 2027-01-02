"""A `where` over a partitioned Delta table keeps the files it doesn't rule out (#7113): the
log writes a file's path as a URI, in which a partition's value is encoded twice."""

from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify.io.delta
from _engines import PROFILED
from sverify.io import DeltaSource
from sverify.io.delta import file_stats
from test_delta_vectors import delete_by_vector

TEXTS = ["a b", "a%20b", "x%y", "a/b", "a:b", "é", "plain", None]
MOMENTS = [datetime(2026, 1, day, 2, 3, 4, 5) for day in range(1, 8)]
PARTITIONS = {
    "text": pa.array(TEXTS, pa.string()),
    "timestamp": pa.array([*MOMENTS, None], pa.timestamp("us")),
}
KEYS = list(range(len(TEXTS)))


def table_by(path: Path, kind: str, feed: bool = False) -> str:
    """One file for each of 8 partitions, each with the row `k` of its position."""
    rows = pa.table({"k": KEYS, "p": PARTITIONS[kind]})
    settings = {"delta.enableChangeDataFeed": str(feed).lower()}
    write_deltalake(str(path), rows, partition_by=["p"], configuration=settings)
    return str(path)


def keys(rows: Any) -> list[int]:
    return sorted(pa.table(rows)["k"].to_pylist())


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("feed", [True, False])
@pytest.mark.parametrize("kind", PARTITIONS)
def test_a_where_keeps_every_partitions_rows(tmp_path, kind: str, feed: bool, engine: Any) -> None:
    uri = table_by(tmp_path / "t", kind, feed)
    source = DeltaSource(uri, name="t", where="k < 50")
    assert source.snapshot().table.sort_by("k")["p"].to_pylist() == PARTITIONS[kind].to_pylist()
    node = source.pipe(lambda t: t.select("k", "p"))
    node.refresh(engine=engine)
    assert keys(node.to_arrow()) == KEYS
    more = pa.table({"k": [10, 99], "p": PARTITIONS[kind].take(pa.array([0, 1]))})
    write_deltalake(uri, more, mode="append")
    DeltaTable(uri).delete("k = 2")
    node.refresh(engine=engine, audit=True)
    assert keys(node.to_arrow()) == [0, 1, 3, 4, 5, 6, 7, 10]


@pytest.mark.parametrize("kind", PARTITIONS)
def test_a_deletion_vector_finds_its_file(tmp_path, kind: str) -> None:
    uri = table_by(tmp_path / "t", kind)
    for k in (0, 5):
        delete_by_vector(tmp_path / "t", "k", k)
    for where in (None, "k < 50"):
        source = DeltaSource(uri, name="t", where=where)
        assert keys(source.snapshot().table) == [1, 2, 3, 4, 6, 7]
        node = source.pipe(lambda t: t.select("k"))
        node.refresh(engine="duckdb")
        assert keys(node.to_arrow()) == [1, 2, 3, 4, 6, 7]


def test_only_the_files_that_where_keeps_are_read(tmp_path, monkeypatch) -> None:
    uri = table_by(tmp_path / "t", "text")
    whole = sverify.io.delta._read
    monkeypatch.setattr(sverify.io.delta, "_read", lambda _dt: pytest.fail("read as a whole"))
    source = DeltaSource(uri, name="t", where="k < 2")
    assert keys(source.snapshot().table) == [0, 1]
    # Where a name isn't found, the whole table is read, and no file is left out.
    monkeypatch.setattr(sverify.io.delta, "_read", whole)
    dt = DeltaTable(uri)
    assert sverify.io.delta._read_files(dt, [*file_stats(dt), "elsewhere.parquet"]) is None
    monkeypatch.setattr(sverify.io.delta, "unquote", str)
    assert keys(source.snapshot().table) == [0, 1]
