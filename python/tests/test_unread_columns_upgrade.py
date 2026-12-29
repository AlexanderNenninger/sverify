"""Sinks that sverify 0.13.0 wrote on Polars over a table with a column the query never
names (#6515, #6516, ruling 648). The plan no longer holds some of these columns, so their
nodes are computed again once; where the source has dropped rows, the refresh stops."""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("deltalake")
pytest.importorskip("polars")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from sverify.errors import SinkKept  # noqa: E402

DATA = Path(__file__).parent / "data" / "unread_columns"
_spec = importlib.util.spec_from_file_location("unread_column_nodes", DATA / "nodes.py")
assert _spec is not None and _spec.loader is not None
nodes: Any = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nodes)

#: 0.13.0 refused these on Polars.
REFUSED = {"struct32-sql", "struct32-filter", "struct32-group"}
#: 0.13.0's plan held the column.
RECOMPUTED = {
    *("struct64-sql", "struct64-filter", "struct64-group"),
    *("mapstruct-sql", "mapstruct-filter", "mapstruct-group"),
    *("list64-ibis", "list64-sql", "list64-filter", "list64-group"),
    *("list32-ibis", "list32-sql", "list32-filter", "list32-group"),
}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    shutil.copytree(DATA / "tables-0.13.0", tmp_path / "t")
    return tmp_path / "t"


def stored(root: Path, name: str) -> list[tuple[Any, ...]]:
    table = DeltaTable(str(root / name)).to_pyarrow_table()
    return sorted(tuple(r.values()) for r in table.to_pylist())


def test_which_nodes_are_computed_again(root: Path) -> None:
    resumed, computed = set(), set()
    for name in nodes.NAMES:
        if name in REFUSED:
            assert not (root / name).exists()
            continue
        kind = name.split("-")[0]
        shutil.rmtree(root / f"{kind}_in")
        shutil.copytree(DATA / "tables-0.13.0" / f"{kind}_in", root / f"{kind}_in")
        write_deltalake(root / f"{kind}_in", nodes.rows(kind, [3]), mode="append")
        report = str(nodes.node(name, root).refresh(engine="polars"))
        (resumed if "resumed from" in report else computed).add(name)
        assert [r[0] for r in stored(root, name)] == [1, 2, 3], name
        again = str(nodes.node(name, root).refresh(engine="polars"))
        assert "resumed from" in again, name  # once
    assert computed == RECOMPUTED
    assert resumed == {*nodes.NAMES} - RECOMPUTED - REFUSED


@pytest.mark.parametrize("name", nodes.FEEDS)
@pytest.mark.parametrize("added", [[], [11, 12]], ids=["no new row", "new rows"])
def test_a_source_that_dropped_rows_stops_the_refresh(root: Path, name: str, added: Any) -> None:
    """Rows 1 to 4 are in no source any more, only in what the sink holds."""
    before = stored(root, name), DeltaTable(str(root / name)).version()
    (root / "feed.json").write_text(json.dumps([*range(5, 11), *added]))
    for _ in range(2):
        with pytest.raises(SinkKept):
            nodes.node(name, root).refresh(engine="polars")
        assert (stored(root, name), DeltaTable(str(root / name)).version()) == before


@pytest.mark.parametrize("name", nodes.FEEDS)
def test_a_source_that_has_its_rows_is_read_again(root: Path, name: str) -> None:
    (root / "feed.json").write_text(json.dumps([*range(1, 12)]))
    nodes.node(name, root).refresh(engine="polars")
    if name == "feed-select":
        assert stored(root, name) == [(k,) for k in range(1, 12)]
    else:
        assert sum(r[-1] for r in stored(root, name)) == 11
