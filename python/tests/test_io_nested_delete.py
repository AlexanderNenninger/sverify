"""A stored node with a list or struct column takes deletes and updates
(#5734): pyarrow can't group rows by such a column to find them in the files."""

import warnings

import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.io import Changes, DeltaSink, DeltaSource, IcebergSink, IcebergSource, StaticSource

INT = pa.int64()
KINDS = {
    "list": (pa.list_(INT), [[1, 2], [3], None, [], [None]]),
    "struct": (pa.struct([("a", INT)]), [{"a": 1}, {"a": 2}, None, {"a": None}, {"a": 5}]),
    "list of structs": (
        pa.list_(pa.struct([("a", INT)])),
        # No NULL: pyiceberg 0.12 writes a NULL list of structs as [].
        [[{"a": 1}], [{"a": 2}], [], [{"a": None}], [{"a": 1}, {"a": 1}]],
    ),
}


@sv.transform()
def kept(t):
    return t.select("x", "v")


def _iceberg(tmp_path):
    pytest.importorskip("pyiceberg")
    from pyiceberg.catalog.sql import SqlCatalog

    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("q", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    return IcebergSink(cat, "db.kept"), IcebergSource(cat, "db.kept")


def _delta(tmp_path):
    pytest.importorskip("deltalake")
    return DeltaSink(str(tmp_path / "kept")), DeltaSource(str(tmp_path / "kept"))


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("made", [_iceberg, _delta])
@pytest.mark.parametrize("kind", KINDS)
def test_a_row_is_deleted_and_updated(tmp_path, kind, made, engine):
    if engine == "duckdb" and "struct" in kind:
        pytest.skip("DuckDB's SQL has no struct columns yet (#94)")
    type_, values = KINDS[kind]
    schema = pa.schema([("x", INT), ("v", type_)])

    def rows(*pairs) -> pa.Table:
        return pa.Table.from_pylist([{"x": x, "v": v} for x, v in pairs], schema)

    def held() -> list[tuple]:
        table = stored.snapshot().table.to_pylist()
        return sorted(((r["x"], r["v"]) for r in table), key=repr)

    sink, stored = made(tmp_path)
    now = [*enumerate(values), (0, values[0])]  # one row twice
    source = StaticSource(rows(*now), name="t")
    node = kept(source).write(sink)
    node.refresh(engine=engine)
    steps = [([(0, values[0])], []), ([(1, values[1]), (2, values[2])], [(1, values[0])])]
    for deletes, inserts in [*steps, ([], [(9, values[1])])]:
        source.apply(Changes(deletes=rows(*deletes), inserts=rows(*inserts)))
        for row in deletes:
            now.remove(row)
        now += inserts
        node.refresh(engine=engine)
        assert held() == sorted(now, key=repr)
    assert node.refresh(engine=engine, audit=True).writes[0].mode == "skipped"
