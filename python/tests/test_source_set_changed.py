"""A node started over another own source than its sink recorded computes again
from it, and raises no `KeyError` (G31, #5697)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from sverify.io import Batch, DeltaSink, Source

pytest.importorskip("deltalake")
from deltalake import DeltaTable  # noqa: E402

SCHEMA = pa.schema([("k", pa.int64())])
ROWS = pa.table({"k": pa.array([1, 2], pa.int64())})


class Rows(Source):
    """Two rows at once, restorable at their cursor."""

    def __init__(self, name: str) -> None:
        super().__init__(name, schema=SCHEMA, assumes="k only grows")

    def read(self, since: Any) -> Batch | None:
        return Batch(table=ROWS, cursor=2) if since is None else None

    def restore(self, cursor: Any) -> pa.Table:
        return ROWS


@sv.transform()
def keep(src: Any) -> Any:
    return src.select("k")


def held(path: Path) -> list[int]:
    return sorted(DeltaTable(str(path)).to_pyarrow_table()["k"].to_pylist())


def test_a_node_over_another_own_source_computes_again(tmp_path: Path) -> None:
    sink = tmp_path / "out"
    keep(Rows("a")).write(DeltaSink(str(sink))).refresh()
    again = keep(Rows("b")).write(DeltaSink(str(sink)))
    started = str(again.refresh().nodes[0].started)
    assert "stored from a" in started, started
    assert held(sink) == [1, 2]
