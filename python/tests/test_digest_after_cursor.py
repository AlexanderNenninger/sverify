"""A source whose first read has no cursor and a later one has: the sink records
the new cursor with no digest of the old read, and a restart goes on (G23,
#5697)."""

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


def table(*ks: int) -> pa.Table:
    return pa.table({"k": pa.array(ks, pa.int64())})


class Reads(Source):
    """The first read can't name its position (cursor None), the second can."""

    def __init__(self) -> None:
        super().__init__("src", schema=SCHEMA, assumes="k only grows")
        self.reads = 0

    def read(self, since: Any) -> Batch | None:
        self.reads += 1
        if since is not None:
            return None
        return Batch(
            table=table(1) if self.reads == 1 else table(1, 2),
            cursor=None if self.reads == 1 else 2,
            kind="snapshot",
        )

    def restore(self, cursor: Any) -> pa.Table:
        return table(1, 2)


@sv.transform()
def keep(src: Any) -> Any:
    return src.select("k")


def test_a_restart_goes_on_from_the_new_cursor(tmp_path: Path) -> None:
    sink = str(tmp_path / "out")
    job = keep(Reads()).write(DeltaSink(sink))
    job.refresh()
    job.refresh()
    keep(Reads()).write(DeltaSink(sink)).refresh()
    assert sorted(DeltaTable(sink).to_pyarrow_table()["k"].to_pylist()) == [1, 2]
