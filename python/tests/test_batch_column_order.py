"""Tuples of an own versioned source's batch are in the column order of the
batch's schema, also where a new version of the table lists its columns in
another order (G6, #5698)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from sverify._pipe import Pipeable
from sverify.io import DeltaSink, Snapshot, SourceBatch

pytest.importorskip("deltalake")
from deltalake import DeltaTable  # noqa: E402

AB = pa.schema([("a", pa.int64()), ("b", pa.int64())])
BA = pa.schema([("b", pa.int64()), ("a", pa.int64())])


class Versions(Pipeable):
    """A table of the user's own, in two versions: v1 lists its columns the
    other way round, and its change inserts one row."""

    def __init__(self, inserts: Any) -> None:
        self.name = "src"
        self.version = 0
        self.inserts = inserts
        self.tables = {
            0: pa.table({"a": [1], "b": [10]}, AB),
            1: pa.table({"b": [10, 20], "a": [1, 2]}, BA),
        }

    def schema(self) -> pa.Schema:
        return self.tables[self.version].schema

    def latest(self) -> int:
        return self.version

    def snapshot(self, version: int | None = None) -> Snapshot:
        v = self.version if version is None else version
        return Snapshot(version=v, table=self.tables[v], facts=[])

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        end = self.version if until is None else until
        if since == end:
            return SourceBatch.unchanged(since)
        return SourceBatch.from_changes(
            since, end, assumes="own", schema=self.tables[end].schema, inserts=self.inserts
        )


@sv.transform()
def keep(src: Any) -> Any:
    return src.select("a", "b")


@pytest.mark.parametrize(
    "inserts",
    [[(20, 2)], pa.table({"b": [20], "a": [2]}, BA)],
    ids=["tuples", "an Arrow table"],
)
def test_tuples_are_in_the_batchs_column_order(tmp_path: Path, inserts: Any) -> None:
    source = Versions(inserts)
    job = keep(source).write(DeltaSink(str(tmp_path / "out")))
    job.refresh()
    source.version = 1
    job.refresh()
    rows = DeltaTable(str(tmp_path / "out")).to_pyarrow_table().to_pylist()
    assert sorted((r["a"], r["b"]) for r in rows) == [(1, 10), (2, 20)]
