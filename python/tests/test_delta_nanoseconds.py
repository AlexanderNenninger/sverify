"""A Delta table holds microseconds: a node's nanoseconds are stored where that
drops no digit, and refused where it would (#5512)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.io import DeltaSink, StaticSource

pytest.importorskip("deltalake")
from deltalake import DeltaTable  # noqa: E402

ENGINES = [e for e in PROFILED if e != "spark"]  # Spark refuses nanoseconds itself
DAY = 1_704_067_200_000_000  # in microseconds
NS = pa.timestamp("ns")


def rows(*ns: int) -> pa.Table:
    return pa.table({"a": pa.array(range(len(ns)), pa.int64()), "x": pa.array(ns, NS)})


def refresh(path: Path, engine: str, table: pa.Table, *columns: str) -> Any:
    node = StaticSource(table, name="t").pipe(sv.transform()(lambda t: t.select(*columns)))
    return node.write(DeltaSink(str(path))).refresh(engine=engine)


def stored(path: Path) -> pa.ChunkedArray:
    table = DeltaTable(str(path)).to_pyarrow_table()
    return table.sort_by("a").column("x")


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("how", ["new", "added"])
def test_nanoseconds_that_fit_are_stored(tmp_path: Path, engine: str, how: str) -> None:
    path, table = tmp_path / "out", rows(DAY * 1000, DAY * 1000 + 7000)
    if how == "added":
        refresh(path, engine, table, "a")
    for _ in range(2):  # and the node reads its table again
        refresh(path, engine, table, "a", "x")
        assert stored(path).type == pa.timestamp("us")
        assert stored(path).cast(pa.int64()).to_pylist() == [DAY, DAY + 7]


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("how", ["new", "added"])
def test_a_finer_digit_is_refused_and_nothing_is_written(
    tmp_path: Path, engine: str, how: str
) -> None:
    path, table = tmp_path / "out", rows(DAY * 1000, DAY * 1000 + 1234)
    if how == "added":
        refresh(path, engine, table, "a")
    with pytest.raises(ValueError, match="'x' has timestamps finer than a microsecond"):
        refresh(path, engine, table, "a", "x")
    if how == "new":
        assert not DeltaTable.is_deltatable(str(path))
    else:
        assert DeltaTable(str(path)).to_pyarrow_table().column_names == ["a"]


@pytest.mark.parametrize("engine", ENGINES)
def test_a_change_is_merged_and_a_finer_digit_in_it_refused(tmp_path: Path, engine: str) -> None:
    """Files that arrive later: only the change is written, and checked."""
    data, path = tmp_path / "in", tmp_path / "out"
    data.mkdir()

    def arrive(name: str, a: int, ns: int) -> None:
        table = pa.table({"a": pa.array([a], pa.int64()), "x": pa.array([ns], NS)})
        pq.write_table(table, data / name)

    arrive("1.parquet", 0, DAY * 1000)
    source = sv.io.from_files(str(data), name="t")
    node = source.pipe(sv.transform()(lambda t: t.select("a", "x"))).write(DeltaSink(str(path)))
    node.refresh(engine=engine)
    arrive("2.parquet", 1, DAY * 1000 + 5000)
    assert node.refresh(engine=engine).writes[0].mode == "merge"
    assert stored(path).cast(pa.int64()).to_pylist() == [DAY, DAY + 5]
    version = DeltaTable(str(path)).version()
    arrive("3.parquet", 2, DAY * 1000 + 1)
    with pytest.raises(ValueError, match="finer than a microsecond"):
        node.refresh(engine=engine)
    assert DeltaTable(str(path)).version() == version
