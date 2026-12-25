"""A window in the node's query, not in a source's `where`, is computed on
every refresh: the place the refusal of #5740 sends users to."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.io import DeltaSink, DeltaSource

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

SCHEMA = pa.schema([("id", pa.int64()), ("ts", pa.timestamp("us", tz="UTC"))])


@sv.transform()
def recent(t: Any) -> Any:
    return t.filter(t.ts > ibis.now() - ibis.interval(seconds=2)).select("id")


def at(seconds_ago: float) -> Any:
    from datetime import UTC, datetime, timedelta

    return datetime.now(UTC) - timedelta(seconds=seconds_ago)


def test_a_row_enters_and_an_old_one_leaves_with_a_later_refresh(tmp_path: Path) -> None:
    src, out = str(tmp_path / "t"), str(tmp_path / "out")
    rows = [{"id": 1, "ts": at(0)}, {"id": 2, "ts": at(86400)}]
    write_deltalake(src, pa.Table.from_pylist(rows, SCHEMA))
    recent(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh()
    assert sorted(DeltaTable(out).to_pyarrow_table()["id"].to_pylist()) == [1]
    time.sleep(3)
    write_deltalake(src, pa.Table.from_pylist([{"id": 3, "ts": at(0)}], SCHEMA), mode="append")
    recent(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh()
    assert sorted(DeltaTable(out).to_pyarrow_table()["id"].to_pylist()) == [3]
