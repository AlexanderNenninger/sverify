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

#: Seconds. The window is well above a slow proof, and the row that falls out of it
#: is far outside it, so a slow runner doesn't change what the test sees.
WINDOW = 10
SCHEMA = pa.schema([("id", pa.int64()), ("ts", pa.timestamp("us"))])


@sv.transform()
def recent(t: Any) -> Any:
    return t.filter(t.ts > ibis.now() + ibis.interval(seconds=-WINDOW)).select("id")


def at(seconds_ago: float) -> Any:
    from datetime import UTC, datetime, timedelta

    return (datetime.now(UTC) - timedelta(seconds=seconds_ago)).replace(tzinfo=None)


@pytest.mark.slow
def test_a_row_enters_and_an_old_one_leaves_with_a_later_refresh(tmp_path: Path) -> None:
    src, out = str(tmp_path / "t"), str(tmp_path / "out")
    rows = [{"id": 1, "ts": at(0)}, {"id": 2, "ts": at(86400)}]
    write_deltalake(src, pa.Table.from_pylist(rows, SCHEMA))
    recent(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh()
    assert sorted(DeltaTable(out).to_pyarrow_table()["id"].to_pylist()) == [1]
    time.sleep(WINDOW + 1)
    write_deltalake(src, pa.Table.from_pylist([{"id": 3, "ts": at(0)}], SCHEMA), mode="append")
    recent(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh()
    assert sorted(DeltaTable(out).to_pyarrow_table()["id"].to_pylist()) == [3]


def test_moving_the_condition_from_the_source_into_the_query_computes_the_node_again(
    tmp_path: Path,
) -> None:
    """The path the refusal sends users down: a sink written under a source's
    `where` is rebuilt, whole, when the condition moves into the query."""

    @sv.transform()
    def ids(t: Any) -> Any:
        return t.select("id")

    @sv.transform()
    def big(t: Any) -> Any:
        return t.filter(t.id > 1).select("id")

    src, out = str(tmp_path / "t"), str(tmp_path / "out")
    write_deltalake(src, pa.Table.from_pylist([{"id": 1, "ts": at(0)}], SCHEMA))
    ids(DeltaSource(src, name="t", where="id > 0")).write(DeltaSink(out)).refresh()
    write_deltalake(src, pa.Table.from_pylist([{"id": 2, "ts": at(0)}], SCHEMA), mode="append")
    big(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh()
    assert sorted(DeltaTable(out).to_pyarrow_table()["id"].to_pylist()) == [2]
