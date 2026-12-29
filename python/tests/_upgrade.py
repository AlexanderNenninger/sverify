"""Upgrade tests: nodes over sinks that an earlier sverify wrote. Each `data/<folder>/`
holds those tables and the `nodes.py` that wrote them."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from sverify.errors import SinkKept

DATA = Path(__file__).parent / "data"


def load_nodes(folder: str) -> Any:
    """The module `data/<folder>/nodes.py`."""
    spec = importlib.util.spec_from_file_location(f"{folder}_nodes", DATA / folder / "nodes.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def assert_kept(nodes: Any, name: str, root: Path, added: list[int], engine: str) -> None:
    """The source no longer gives the rows 1 to 4, which only the sink of `name` still holds:
    every refresh stops, and the table stays as it is."""
    from deltalake import DeltaTable

    def state() -> tuple[int, Any]:
        table = DeltaTable(str(root / name))
        return table.version(), table.to_pyarrow_table()

    before = state()
    (root / "feed.json").write_text(json.dumps([*range(5, 11), *added]))
    for _ in range(2):
        with pytest.raises(SinkKept):
            nodes.node(name, root).refresh(engine=engine)
        assert state() == before
