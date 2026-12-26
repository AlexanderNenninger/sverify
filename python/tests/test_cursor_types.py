"""Cursors are the same only when their JSON values are the same type too: `True`, `1` and `1.0`
are three cursors (#5752), wherever two cursors are compared."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from sverify._cursor import UNRECORDED, same_cursor
from sverify.io import Batch, DeltaSink, Source

pytest.importorskip("deltalake")
import deltalake  # noqa: E402


@pytest.mark.parametrize(
    ("a", "b"),
    [(True, 1), (1, 1.0), (False, 0), ({"o": True}, {"o": 1}), ([1], [1.0]), (UNRECORDED, 1)],
)
def test_distinct_json_values_are_distinct_cursors(a: Any, b: Any) -> None:
    assert not same_cursor(a, b) and not same_cursor(b, a)


@pytest.mark.parametrize(
    "a",
    [None, 1, 1.0, True, "1", {"b": 1, "a": [1, 2]}, {"$cursor": "date", "value": "2026-01-01"}],
)
def test_equal_json_values_are_the_same_cursor(a: Any) -> None:
    assert same_cursor(a, a) and same_cursor(a, __import__("copy").deepcopy(a))
    assert same_cursor(UNRECORDED, UNRECORDED)


SCHEMA = pa.schema([("id", pa.int64())])


def _rows(*ids: int) -> pa.Table:
    return pa.table({"id": pa.array(ids, pa.int64())}, schema=SCHEMA)


class Tokens(Source):
    """Cursor `True`: rows 1; cursor `1`: rows 1, 2; cursor `2`: rows 1, 2, 3."""

    def __init__(self, at: Any) -> None:
        super().__init__("t", assumes="id only grows", schema=SCHEMA)
        self.at = at

    def _table(self, cursor: Any) -> pa.Table:
        if cursor is True:
            return _rows(1)
        return _rows(1, 2) if cursor == 1 else _rows(1, 2, 3)

    def read(self, since: Any) -> Batch | None:
        if since is None:
            return Batch(table=self._table(self.at), cursor=self.at)
        if self.at == 2 and since != 2:
            return Batch(table=_rows(2, 3) if since is True else _rows(3), cursor=2)
        return None

    def restore(self, cursor: Any) -> Any:
        return self._table(cursor)


@sv.transform()
def ids(t: Any) -> Any:
    return t.select("id")


@sv.transform()
def keys(t: Any) -> Any:
    return t.select(k=t.id)


def _held(path: Path) -> list[int]:
    table = deltalake.DeltaTable(str(path)).to_pyarrow_table()
    return sorted(table.column(0).to_pylist())


def test_two_sinks_at_true_and_one_each_get_their_own_rows(tmp_path: Path) -> None:
    """The cursors `True` and `1` name different reads: one source restored at `True`, the
    other at `1`, and a job at `2` gives each sink what it lacks, no row twice."""
    one, two = tmp_path / "one", tmp_path / "two"
    Tokens(True).pipe(ids).write(DeltaSink(str(one))).refresh()
    Tokens(1).pipe(keys).write(DeltaSink(str(two))).refresh()
    assert (_held(one), _held(two)) == ([1], [1, 2])
    shared = Tokens(2)
    shared.pipe(ids).write(DeltaSink(str(one))).refresh()
    shared.pipe(keys).write(DeltaSink(str(two))).refresh()
    assert (_held(one), _held(two)) == ([1, 2, 3], [1, 2, 3])
