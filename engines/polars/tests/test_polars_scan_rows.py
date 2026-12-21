"""Polars's scan keeps every row it should: the files an equality delete does not
apply to keep their matching rows, and a scan that reads no column keeps each
file's row count (#4488, #4489)."""

import ibis
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from sverify._scan import EqualityDelete, Scan
from sverify.ibis_substrait import to_substrait_json
from sverify_polars import engine as E
from sverify_polars.scan import lazy_scan

pytestmark = pytest.mark.backend("polars")


def _write(path, table: pa.Table, field_id: str) -> str:
    schema = pa.schema(
        [pa.field(f.name, f.type, metadata={"PARQUET:field_id": field_id}) for f in table.schema]
    )
    pq.write_table(table.cast(schema), path)
    return str(path)


def _rows(scan: Scan) -> pa.Table:
    t = ibis.table(ibis.Schema.from_pyarrow(scan.schema), name="t")
    return E.run(to_substrait_json(t.select(*t.columns)), {"t": lazy_scan(scan)})


def test_an_equality_delete_leaves_the_files_it_does_not_apply_to(tmp_path) -> None:
    one = pa.table({"id": pa.array([7], pa.int64())})
    a, b, c = (_write(tmp_path / f"{n}.parquet", one, "1") for n in "abc")
    delete = _write(tmp_path / "delete.parquet", one, "1")
    scan = Scan(
        files=(a, b, c),
        schema=one.schema,
        field_ids=(1,),
        equality=(EqualityDelete(delete, (1,), ("id",), (c,)),),
    )
    assert _rows(scan).column("id").to_pylist() == [7, 7]


def test_a_scan_of_columns_the_file_lacks_keeps_the_rows(tmp_path) -> None:
    old = pa.table({"old": pa.array([1, 2, 3], pa.int64())})
    path = _write(tmp_path / "old.parquet", old, "1")
    scan = Scan(files=(path,), schema=pa.schema([pa.field("new", pa.int64())]), field_ids=(2,))
    assert _rows(scan).column("new").to_pylist() == [None, None, None]


def test_a_scan_of_partition_columns_only_keeps_the_rows(tmp_path) -> None:
    old = pa.table({"old": pa.array([1, 2, 3], pa.int64())})
    path = _write(tmp_path / "old.parquet", old, "1")
    schema = pa.schema([pa.field("p", pa.int64())])
    partitions = pa.table({"file": [path], "p": pa.array([5], pa.int64())})
    scan = Scan(files=(path,), schema=schema, field_ids=(2,), partitions=partitions)
    assert _rows(scan).column("p").to_pylist() == [5, 5, 5]
