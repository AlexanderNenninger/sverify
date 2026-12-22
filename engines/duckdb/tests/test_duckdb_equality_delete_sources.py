"""An equality delete matches the values the scan's rows have (#4492): a
partition column's value comes from the descriptor, and a column read by its
physical name is read from the file's own name for it."""

import pyarrow as pa
import pyarrow.parquet as pq

from sverify._scan import EqualityDelete, Scan
from sverify_duckdb.scan import read_scan


def _with_id(table: pa.Table, field_id: int) -> pa.Table:
    """The delete file's column carries the Iceberg field id the scan names."""
    field = table.schema.field(0).with_metadata({"PARQUET:field_id": str(field_id)})
    return table.cast(pa.schema([field]))


def test_a_delete_on_a_partition_column_reads_the_descriptors_value(tmp_path):
    one, two, dele = tmp_path / "one.parquet", tmp_path / "two.parquet", tmp_path / "del.parquet"
    pq.write_table(pa.table({"a": [1, 2]}), one)
    pq.write_table(pa.table({"a": [3]}), two)
    pq.write_table(_with_id(pa.table({"p": ["x"]}), 2), dele)
    scan = Scan(
        (str(one), str(two)),
        pa.schema([("a", pa.int64()), ("p", pa.string())]),
        partitions=pa.table({"file": [str(one), str(two)], "p": ["x", "y"]}),
        equality=(EqualityDelete(str(dele), (2,), ("p",), (str(one),)),),
    )
    assert read_scan(scan).to_pylist() == [{"a": 3, "p": "y"}]


def test_a_delete_on_a_column_with_a_physical_name_reads_the_files_column(tmp_path):
    data, dele = tmp_path / "data.parquet", tmp_path / "del.parquet"
    pq.write_table(pa.table({"col-1": [1, 2, 3]}), data)
    pq.write_table(_with_id(pa.table({"id": [2]}), 1), dele)
    scan = Scan(
        (str(data),),
        pa.schema([("id", pa.int64())]),
        physical=("col-1",),
        equality=(EqualityDelete(str(dele), (1,), ("id",), (str(data),)),),
    )
    assert read_scan(scan).column("id").to_pylist() == [1, 3]
