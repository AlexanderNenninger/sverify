"""Sinks that sverify 0.13.0 wrote for a query with a `NULL` whose type only the plan states.
Where the query groups by it (#6709), or reads it from a list (#6591), the node is computed again
once (ruling 675); elsewhere the refresh goes on. A column keeps its stored type though a new sink
has another (#6733, ruling 644)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from _upgrade import DATA, assert_kept, load_nodes  # noqa: E402

nodes = load_nodes("null_keys")


@pytest.fixture(params=nodes.ENGINES)
def engine(request: pytest.FixtureRequest) -> str:
    pytest.importorskip(request.param)
    return request.param


@pytest.fixture
def root(engine: str, tmp_path: Path) -> Path:
    shutil.copytree(DATA / "null_keys" / "tables-0.13.0" / engine, tmp_path / "t")
    return tmp_path / "t"


def stored(root: Path, name: str) -> tuple[Any, list[tuple[Any, ...]]]:
    table = DeltaTable(str(root / name)).to_pyarrow_table()
    return table.schema, sorted((tuple(r.values()) for r in table.to_pylist()), key=str)


@pytest.mark.parametrize("name", nodes.QUERIES)
def test_which_nodes_are_computed_again(name: str, engine: str, root: Path) -> None:
    if not (root / name).exists():
        pytest.skip("0.13.0 refused the query on this engine")
    before = stored(root, name)
    report = str(nodes.node(name, root).refresh(engine=engine))
    again = name in nodes.MOVED or name in nodes.READ
    assert ("the plan changed" in report) == again
    assert ("resumed from" in report) != again
    assert stored(root, name) == before
    write_deltalake(root / "in", nodes.rows([7, 8]), mode="append")
    report = str(nodes.node(name, root).refresh(engine=engine))
    assert "resumed from" in report and "the plan changed" not in report  # once
    nodes.node(name, root, lambda n: nodes.DeltaSink(str(root / "new" / n))).refresh(engine=engine)
    schema, rows = stored(root, name)
    assert schema == before[0]
    assert rows == stored(root / "new", name)[1]


@pytest.mark.parametrize("name", nodes.FEEDS)
def test_a_source_that_dropped_rows_stops_the_refresh(name: str, engine: str, root: Path) -> None:
    if not (root / name).exists():
        pytest.skip("0.13.0 refused the query on this engine")
    assert_kept(nodes, name, root, [11, 12], engine)
