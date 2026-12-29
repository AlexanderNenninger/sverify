"""Sinks that sverify 0.13.0 wrote for a query grouped by a cast to BIGINT (#6519, ruling 651).
The plan now holds the cast, so their nodes are computed again once and the table keeps its
column type; where the source has dropped rows, the refresh stops."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from _upgrade import DATA, assert_kept, load_nodes  # noqa: E402

nodes = load_nodes("wide_keys")


@pytest.fixture(params=nodes.ENGINES)
def engine(request: pytest.FixtureRequest) -> str:
    pytest.importorskip(request.param)
    return request.param


@pytest.fixture
def root(engine: str, tmp_path: Path) -> Path:
    shutil.copytree(DATA / "wide_keys" / "tables-0.13.0" / engine, tmp_path / "t")
    return tmp_path / "t"


def stored(root: Path, name: str) -> tuple[Any, list[tuple[Any, ...]]]:
    table = DeltaTable(str(root / name)).to_pyarrow_table()
    return table.schema, sorted((tuple(r.values()) for r in table.to_pylist()), key=str)


@pytest.mark.parametrize("name", [*nodes.WIDE, *nodes.SAME])
def test_which_nodes_are_computed_again(name: str, engine: str, root: Path) -> None:
    before = stored(root, name)
    report = str(nodes.node(name, root).refresh(engine=engine))
    assert ("the plan changed" in report) == (name in nodes.WIDE)
    assert ("resumed from" in report) == (name in nodes.SAME)
    assert stored(root, name) == before
    for change in ("append", "delete"):
        if change == "append":
            write_deltalake(root / "in", nodes.rows([7, 8]), mode="append")
        else:
            DeltaTable(str(root / "in")).delete("k = 1")
        report = str(nodes.node(name, root).refresh(engine=engine))
        assert "resumed from" in report and "overwrite" not in report  # once
    fresh = nodes.node(name, root, lambda n: nodes.DeltaSink(str(root / "new" / n)))
    fresh.refresh(engine=engine)
    schema, rows = stored(root, name)
    assert schema == before[0]
    assert rows == stored(root / "new", name)[1]


@pytest.mark.parametrize("name", nodes.FEEDS)
@pytest.mark.parametrize("added", [[], [11, 12]], ids=["no new row", "new rows"])
def test_a_source_that_dropped_rows_stops_the_refresh(
    name: str, added: list[int], engine: str, root: Path
) -> None:
    assert_kept(nodes, name, root, added, engine)
