"""Iceberg tables that pyiceberg or an engine alone reads wrong: one that holds a file twice
(#7125), a field with a default for older files (#7127), a `where` over a column that pyiceberg
misreads (#7129), and a type or a struct that changed without a snapshot (#7130, #7131)."""

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED
from sverify._unsupported import noting_lost
from sverify.errors import UnsupportedError
from sverify.io import DeltaSink

pytest.importorskip("pyiceberg")
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.types import DoubleType, LongType

from sverify.io import IcebergSink, IcebergSource
from sverify.io.iceberg import _compaction, _positions, _scan, _tasks

LISTS = pa.list_(pa.struct([("a", pa.int64())]))


@pytest.fixture
def cat(tmp_path: Path) -> SqlCatalog:
    catalog = SqlCatalog("c", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
    catalog.create_namespace("db")
    return catalog


def _add(table: Any, path: Path, rows: pa.Table | None = None) -> None:
    if rows is not None:
        pq.write_table(rows, path)
    table.add_files([f"file://{path}"], check_duplicate_files=False)


def _rows(changes: Any) -> pa.Table:
    return changes.inserts


def _stored(out: Path) -> list[dict[str, Any]]:
    return sorted(DeltaTable(out).to_pyarrow_table().to_pylist(), key=repr)


def _copy(source: IcebergSource, out: Path, *columns: str) -> Any:
    @sv.transform()
    def copied(t):
        return t.select(*(columns or t.columns))

    return copied(source).write(DeltaSink(str(out)))


# --- one file twice (#7125) -------------------------------------------------


def test_a_file_added_again_adds_its_rows_again(cat, tmp_path) -> None:
    rows = pa.table({"x": [1, 2]})
    table = cat.create_table("db.t", schema=rows.schema)
    _add(table, tmp_path / "a.parquet", rows)
    source = IcebergSource(cat, "db.t", name="t")
    first = source.latest()
    _add(table, tmp_path / "b.parquet", pa.table({"x": [3]}))
    _add(table, tmp_path / "a.parquet")
    assert source._native() is None
    assert sorted(source.snapshot().table["x"].to_pylist()) == [1, 1, 2, 2, 3]
    batch = source.changes(first)
    assert batch.changes is not None
    assert sorted(_rows(batch.changes)["x"].to_pylist()) == [1, 2, 3]
    whole = source.changes(0).changes
    assert whole is not None and sorted(_rows(whole)["x"].to_pylist()) == [1, 1, 2, 2, 3]


def test_a_delete_before_the_second_time_leaves_its_rows(cat, tmp_path) -> None:
    """pyiceberg applies a file's deletes by its path, to both times."""
    rows = pa.table({"x": [1, 2]})
    table = cat.create_table("db.t", schema=rows.schema)
    _add(table, tmp_path / "a.parquet", rows)
    (before,) = _tasks(table, table.current_snapshot())
    found = _positions(table, rows.schema, pa.table({"x": [1]}))
    assert found is not None
    from sverify.io.iceberg import _position_deletes

    before.delete_files.update(_position_deletes(table, *found))
    _add(table, tmp_path / "a.parquet")
    again = next(x for x in _tasks(table, table.current_snapshot()) if not x.delete_files)
    assert sorted(_scan(table, [before, again])["x"].to_pylist()) == [1, 2, 2]


def test_a_sink_neither_deletes_in_nor_compacts_a_file_held_twice(cat, tmp_path) -> None:
    """A position delete and a removal are by path, and would take both copies."""
    rows = pa.table({"x": [1, 2]})
    table = cat.create_table("db.t", schema=rows.schema)
    _add(table, tmp_path / "a.parquet", rows)
    _add(table, tmp_path / "a.parquet")
    assert _positions(table, rows.schema, pa.table({"x": [1]})) is None
    assert _compaction(table) == ([], [])


@pytest.mark.parametrize("engine", PROFILED)
def test_a_node_over_a_file_added_again(cat, tmp_path, engine) -> None:
    rows = pa.table({"x": [1, 2]})
    table = cat.create_table("db.t", schema=rows.schema)
    _add(table, tmp_path / "a.parquet", rows)
    node = _copy(IcebergSource(cat, "db.t", name="t"), tmp_path / "old")
    node.refresh(engine=engine)
    _add(table, tmp_path / "a.parquet")
    node.refresh(engine=engine)
    _copy(IcebergSource(cat, "db.t", name="t"), tmp_path / "new").refresh(engine=engine)
    want = [{"x": 1}, {"x": 1}, {"x": 2}, {"x": 2}]
    assert _stored(tmp_path / "old") == _stored(tmp_path / "new") == want
    table.delete("x = 1")
    node.refresh(engine=engine)
    assert _stored(tmp_path / "old") == want[2:]


# --- a default for older files (#7127) --------------------------------------


@pytest.fixture
def defaulted(cat, tmp_path) -> SqlCatalog:
    """`ALTER TABLE ADD COLUMN status BIGINT DEFAULT 7` in format v3, which pyiceberg can't
    write: only the metadata changes."""
    rows = pa.table({"id": [1]})
    table = cat.create_table("db.v2", schema=rows.schema)
    table.append(rows)
    meta = json.loads(Path(table.metadata_location.removeprefix("file://")).read_text())
    meta |= {"format-version": 3, "next-row-id": 1, "last-column-id": 2, "current-schema-id": 1}
    status = {"id": 2, "name": "status", "type": "long", "required": False}
    status |= {"initial-default": 7, "write-default": 7}
    fields = [*meta["schemas"][0]["fields"], status]
    meta["schemas"].append(
        {"type": "struct", "schema-id": 1, "identifier-field-ids": [], "fields": fields}
    )
    for s in meta["snapshots"]:
        s |= {"first-row-id": 0, "added-rows": 1}
    (tmp_path / "v3.metadata.json").write_text(json.dumps(meta))
    cat.register_table("db.t", f"file://{tmp_path}/v3.metadata.json")
    return cat


@pytest.mark.parametrize("where", [None, "status = 7"])
def test_a_source_reads_a_default(defaulted, where) -> None:
    source = IcebergSource(defaulted, "db.t", name="t", where=where)
    assert source._native() is None
    assert source.snapshot().table.to_pylist() == [{"id": 1, "status": 7}]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_node_stores_a_default(defaulted, tmp_path, engine) -> None:
    source = IcebergSource(defaulted, "db.t", name="t")
    _copy(source, tmp_path / "o").refresh(engine=engine)
    assert _stored(tmp_path / "o") == [{"id": 1, "status": 7}]


# --- a `where` over a column that is misread (#7129) ------------------------


@pytest.fixture
def null_list(cat, tmp_path) -> SqlCatalog:
    rows = pa.table({"id": [1, 2], "v": pa.array([None, []], LISTS)})
    table = cat.create_table("db.t", schema=rows.schema)
    _add(table, tmp_path / "a.parquet", rows)
    return cat


@pytest.mark.parametrize("where", ["v IS NULL", "V IS NOT NULL", 'id = 1 OR len("v") = 0'])
def test_a_where_over_a_misread_column_is_refused(null_list, where) -> None:
    """Also for a caller that reads other columns only, and takes note of this one."""
    source = IcebergSource(null_list, "db.t", name="t", where=where)
    for read in (source.snapshot, lambda: source.changes(0)):
        with pytest.raises(UnsupportedError, match="where reads that column"):
            noting_lost({}, read)


def test_a_where_over_another_column_is_read(null_list) -> None:
    lost: dict[str, str] = {}
    source = IcebergSource(null_list, "db.t", name="t", where="id = 1")
    assert noting_lost(lost, source.snapshot).table["id"].to_pylist() == [1]
    assert list(lost) == ["v"]


def test_a_node_whose_where_reads_a_misread_column_is_refused(null_list, tmp_path) -> None:
    source = IcebergSource(null_list, "db.t", name="t", where="v IS NULL")
    with pytest.raises(UnsupportedError, match="where reads that column"):
        _copy(source, tmp_path / "o", "id").refresh(engine="polars")


# --- a changed type without a snapshot (#7130) ------------------------------


def _widened(cat: SqlCatalog) -> Any:
    rows = pa.table({"r": pa.array([0.1, 5.0, None], pa.float32()), "o": [1, 2, 3]})
    table = cat.create_table("db.t", schema=rows.schema)
    table.append(rows)
    return table


def test_a_where_is_tested_again_once_a_column_it_reads_has_another_type(cat) -> None:
    table = _widened(cat)
    source = IcebergSource(cat, "db.t", name="t", where="r = 0.1")
    other = IcebergSource(cat, "db.t", name="t", where="o = 1")
    first = source.latest()
    assert source.snapshot().table.num_rows == other.snapshot().table.num_rows == 1
    with table.update_schema() as update:
        update.update_column("r", DoubleType())
    for _ in range(2):  # two nodes may share the source
        batch = source.changes(first)
        assert batch.fallback is not None and "the type of r" in batch.fallback
        assert batch.snapshot is not None and batch.snapshot.num_rows == 0
    assert other.changes(first).snapshot is None
    table.append(pa.table({"r": [0.1], "o": [4]}))
    batch = source.changes(first)  # the rows there were are tested again, too
    assert batch.snapshot is not None and batch.snapshot["o"].to_pylist() == [4]
    assert source.changes(batch.end).snapshot is None


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_node_over_a_widened_column_is_as_built_anew(cat, tmp_path, engine) -> None:
    table = _widened(cat)
    node = _copy(IcebergSource(cat, "db.t", name="t", where="r = 0.1"), tmp_path / "old", "o")
    node.refresh(engine=engine)
    assert _stored(tmp_path / "old") == [{"o": 1}]
    with table.update_schema() as update:
        update.update_column("r", DoubleType())
    node.refresh(engine=engine)
    assert _stored(tmp_path / "old") == []


# --- a changed struct (#7131) -----------------------------------------------


CHANGES = {
    "add": lambda u: u.add_column(("s", "b"), LongType()),
    "widen": lambda u: u.update_column(("s", "a"), LongType()),
    "drop": lambda u: u.delete_column(("s", "z")),
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("change", CHANGES)
def test_a_struct_that_changed_is_read(cat, tmp_path, change, engine) -> None:
    kind = pa.struct([("a", pa.int32()), ("z", pa.int64())])
    rows = pa.table({"id": [1, 2], "s": pa.array([{"a": 4, "z": 9}, None], kind)})
    table = cat.create_table("db.t", schema=rows.schema)
    table.append(rows)
    with table.update_schema() as update:
        CHANGES[change](update)
    want = cat.load_table("db.t").scan().to_arrow().to_pylist()
    _copy(IcebergSource(cat, "db.t", name="t"), tmp_path / "all").refresh(engine=engine)
    assert _stored(tmp_path / "all") == sorted(want, key=repr)
    _copy(IcebergSource(cat, "db.t", name="t"), tmp_path / "id", "id").refresh(engine=engine)
    assert _stored(tmp_path / "id") == [{"id": 1}, {"id": 2}]


def test_polars_leaves_a_changed_struct_to_the_source(cat) -> None:
    pytest.importorskip("polars")
    from sverify_polars.scan import same_structs

    kind = pa.struct([("a", pa.int32())])
    rows = pa.table({"id": [1], "s": pa.array([{"a": 4}], kind)})
    table = cat.create_table("db.t", schema=rows.schema)
    table.append(rows)
    source = IcebergSource(cat, "db.t", name="t")
    before = source._native()
    with table.update_schema() as update:
        update.add_column(("s", "b"), LongType())
    after = source._native()
    assert before is not None and same_structs(before.scan)
    assert after is not None and not same_structs(after.scan)


def test_a_sink_replaces_a_table_that_holds_a_file_twice(cat, tmp_path) -> None:
    """Another writer adds the sink's own file again: the next change that deletes a row
    replaces the rows, where a position delete would be on both copies."""
    rows = pa.table({"x": [1, 2]})
    table = cat.create_table("db.src", schema=rows.schema)
    table.append(rows)

    @sv.transform()
    def copied(t):
        return t.select("x")

    sink = IcebergSink(cat, "db.out")
    node = copied(IcebergSource(cat, "db.src", name="t")).write(sink)
    node.refresh(engine="duckdb")
    out = cat.load_table("db.out")
    (file,) = out.inspect.files()["file_path"].to_pylist()
    out.add_files([file], check_duplicate_files=False)
    table.delete("x = 1")
    try:
        node.refresh(engine="duckdb")
    except ValueError:
        return  # the other writer's rows are refused, which is fine too
    assert cat.load_table("db.out").scan().to_arrow()["x"].to_pylist() == [2]
