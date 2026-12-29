"""A Delta table dropped and created again at the same version is another
table, also behind the source object that read the old one (G2, #5697): a node
restarted over that object reads the new table whole instead of resuming rows
of the old one."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import PreconditionError
from sverify.io import DeltaSink, DeltaSource

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

SCHEMA = pa.schema([("id", pa.int64()), ("v", pa.int64())])


def table(*rows: tuple[int, int]) -> pa.Table:
    return pa.Table.from_pylist([{"id": i, "v": v} for i, v in rows], SCHEMA)


@sv.transform()
def copy(src: Any) -> Any:
    return src.select("id", "v")


def held(path: Path) -> list[tuple[int, int]]:
    rows = DeltaTable(str(path)).to_pyarrow_table().to_pylist()
    return sorted((r["id"], r["v"]) for r in rows)


@pytest.mark.parametrize("audit", [False, True], ids=["plain", "audit"])
@pytest.mark.parametrize("feed", [False, True], ids=["snapshots", "change feed"])
def test_a_source_object_reads_the_table_created_again(
    tmp_path: Path, feed: bool, audit: bool
) -> None:
    src, out = tmp_path / "src", tmp_path / "out"
    config = {"delta.enableChangeDataFeed": "true"} if feed else None
    write_deltalake(str(src), table((1, 10), (2, 20)), configuration=config)
    source = DeltaSource(str(src), name="src")
    copy(source).write(DeltaSink(str(out))).refresh()
    assert held(out) == [(1, 10), (2, 20)]

    shutil.rmtree(src)
    write_deltalake(str(src), table((7, 70)), configuration=config)
    copy(source).write(DeltaSink(str(out))).refresh(audit=audit)
    assert held(out) == [(7, 70)]

    write_deltalake(str(src), table((8, 80)), mode="append")
    copy(DeltaSource(str(src), name="src")).write(DeltaSink(str(out))).refresh(audit=audit)
    assert held(out) == [(7, 70), (8, 80)]


@sv.transform()
def renamed(src: Any) -> Any:
    return src.select(id=src.id, w=src.v)


def test_two_nodes_over_one_source_object_both_read_the_table_created_again(
    tmp_path: Path,
) -> None:
    """The first node to read the new table must not hide it from the second
    (#5729): a source object remembers one id per version, and both nodes are
    at that version."""
    src = tmp_path / "src"
    write_deltalake(str(src), table((1, 10)))
    source = DeltaSource(str(src), name="src")
    one = copy(source).write(DeltaSink(str(tmp_path / "one")))
    two = renamed(source).write(DeltaSink(str(tmp_path / "two")))
    one.refresh()
    two.refresh()

    shutil.rmtree(src)
    write_deltalake(str(src), table((7, 70)))
    one.refresh()
    two.refresh()
    assert held(tmp_path / "one") == [(7, 70)]
    two_rows = DeltaTable(str(tmp_path / "two")).to_pyarrow_table().to_pylist()
    assert [(r["id"], r["w"]) for r in two_rows] == [(7, 70)]


@sv.transform(requires={"lim": [_.w < 100]})
def limited(src: Any, lim: Any) -> Any:
    return src.join(lim, "id").select("id", "v")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("restart", [False, True], ids=["same job", "restart"])
def test_a_refused_refresh_does_not_hide_the_table_created_again(
    tmp_path: Path, restart: bool, engine: str
) -> None:
    """#5798: the refused refresh had read the new table, and the retry took it for the one
    that the node's rows are from."""
    src, lim, out = (tmp_path / n for n in ("src", "lim", "out"))
    write_deltalake(str(src), table((1, 10), (2, 20)))
    limits = pa.schema([("id", pa.int64()), ("w", pa.int64())])
    write_deltalake(str(lim), pa.table({"id": [1, 2, 7], "w": [1, 1, 1]}, limits))
    a, b = DeltaSource(str(src), name="src"), DeltaSource(str(lim), name="lim")
    node = limited(a, b).write(DeltaSink(str(out)))
    node.refresh(engine=engine)

    shutil.rmtree(src)
    write_deltalake(str(src), table((7, 70)))
    write_deltalake(str(lim), pa.table({"id": [9], "w": [500]}, limits), mode="append")
    with pytest.raises(PreconditionError):
        node.refresh(engine=engine)
    assert held(out) == [(1, 10), (2, 20)]

    DeltaTable(str(lim)).delete("id = 9")
    if restart:
        node = limited(a, b).write(DeltaSink(str(out)))
    node.refresh(engine=engine)
    assert held(out) == [(7, 70)]
