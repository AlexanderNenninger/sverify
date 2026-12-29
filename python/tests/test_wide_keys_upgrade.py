"""Sinks that sverify 0.13.0 wrote for a query grouped by a cast to BIGINT (#6519, ruling 651).
The plan now holds the cast, so their nodes are computed again once and the table keeps its
column type; where the source has dropped rows, the refresh stops."""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from sverify.errors import SinkKept  # noqa: E402

DATA = Path(__file__).parent / "data" / "wide_keys"
_spec = importlib.util.spec_from_file_location("wide_key_nodes", DATA / "nodes.py")
assert _spec is not None and _spec.loader is not None
nodes: Any = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nodes)


@pytest.fixture(params=nodes.ENGINES)
def engine(request: pytest.FixtureRequest) -> str:
    pytest.importorskip(request.param)
    return request.param


@pytest.fixture
def root(engine: str, tmp_path: Path) -> Path:
    shutil.copytree(DATA / "tables-0.13.0" / engine, tmp_path / "t")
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
    """Rows 1 to 4 are in no source any more, only in what the sink holds."""
    before = stored(root, name), DeltaTable(str(root / name)).version()
    (root / "feed.json").write_text(json.dumps([*range(5, 11), *added]))
    for _ in range(2):
        with pytest.raises(SinkKept):
            nodes.node(name, root).refresh(engine=engine)
        assert (stored(root, name), DeltaTable(str(root / name)).version()) == before
