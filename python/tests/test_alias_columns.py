"""A delete finds its row whatever the table's columns are called (#6604): sverify's
own statements gave tables names that a struct or map column could have."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify._state import arrow_of
from sverify.io import Changes, DeltaSink, DeltaSource, StaticSource

deltalake = pytest.importorskip("deltalake")

INT = pa.int64()
KINDS = {
    "struct": (
        lambda c: pa.struct([("id", INT), ("x", INT), (c, INT)]),
        lambda c, i: {"id": -i, "x": 7},
    ),
    "map": (lambda c: pa.map_(pa.string(), INT), lambda c, i: [("k", i)]),
}


class _Copied(StaticSource):
    """A source whose rows the pipeline keeps in the engine's store."""

    _vouches = None


def _rows(kind: str, name: str, ids: list[int]) -> pa.Table:
    of, value = KINDS[kind]
    held = pa.array([value(name, i) for i in ids], of(name))
    return pa.table({"id": pa.array(ids, INT), "x": pa.array([1] * len(ids), INT), name: held})


def _ids(table: Any) -> list[int]:
    return sorted(arrow_of(table).column("id").to_pylist())


def _counted(t: Any) -> Any:
    return t.group_by("id").aggregate(n=t.count(), m=t.x.max())


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("name", ["s", "T", "z", "__sverify_r"])
def test_a_delete_reaches_the_store_and_the_sink(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch, name: str, kind: str, engine: str
) -> None:
    """Spark loads no struct or map column, and its store takes the same statements."""
    monkeypatch.setenv("SVERIFY_ENGINE", engine)
    source = _Copied(_rows(kind, name, [1, 2, 3]), name="t")
    node = sv.transform()(_counted)(source).write(DeltaSink(str(tmp_path / "o")))
    node.refresh(engine=engine)
    for gone, left in (([1], [2, 3]), ([3], [2])):
        source.apply(Changes(deletes=_rows(kind, name, gone)))
        node.refresh(engine=engine)
        assert _ids(node.to_arrow()) == left
        assert _ids(deltalake.DeltaTable(str(tmp_path / "o")).to_pyarrow_table()) == left


@pytest.mark.parametrize("name", ["s", "plain"])
def test_a_delta_table_with_column_mapping(tmp_path: Any, name: str) -> None:
    """DuckDB doesn't read its files with nested columns, so the store holds its rows."""
    path, out = str(tmp_path / "t"), str(tmp_path / "o")
    mapped = {
        "delta.columnMapping.mode": "name",
        "delta.minReaderVersion": "2",
        "delta.minWriterVersion": "5",
    }
    deltalake.write_deltalake(path, _rows("map", name, [1, 2, 3]), configuration=mapped)
    node = sv.transform()(_counted)(DeltaSource(path, name="t")).write(DeltaSink(out))
    node.refresh(engine="duckdb")
    deltalake.DeltaTable(path).delete("id = 1")
    node.refresh(engine="duckdb")
    assert _ids(node.to_arrow()) == [2, 3]
    assert _ids(deltalake.DeltaTable(out).to_pyarrow_table()) == [2, 3]
