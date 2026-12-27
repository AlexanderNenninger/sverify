"""A copy of a scan that a plan follows the order of is in file order, also when the
scan has deleted rows or partition columns, which DuckDB reads through a join
(#6109)."""

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from sverify._scan import Scan
from sverify_duckdb.database import lazy as duckdb
from sverify_duckdb.scan import attach_scan

SIZES = (20_000, 10_000)


def _files(tmp_path):
    files, start = [], 0
    for i, n in enumerate(SIZES):
        f = tmp_path / f"f{i}.parquet"
        pq.write_table(pa.table({"k": list(range(start, start + n))}), f, row_group_size=2_000)
        files.append(str(f))
        start += n
    return tuple(files)


def _scan(files, kind):
    schema = pa.schema([("k", pa.int64())])
    if kind == "deleted":
        deleted = pa.table({"file": [files[1]], "pos": [5]})
        return Scan(files, schema, deleted=deleted), 20_005
    parts = pa.table({"file": list(files), "p": [0, 1]})
    return Scan(files, pa.schema([("k", pa.int64()), ("p", pa.int64())]), partitions=parts), None


@pytest.mark.parametrize("kind", ["deleted", "partitioned"])
def test_the_rows_of_a_copy_are_numbered_in_file_order(tmp_path, kind):
    scan, gone = _scan(_files(tmp_path), kind)
    expected = [k for k in range(sum(SIZES)) if k != gone]
    for _ in range(3):
        db = duckdb.connect()
        drop = attach_scan(scan, db, "t", table=True)
        rows = db.execute("SELECT k FROM t ORDER BY rowid").fetchall()
        drop()
        db.close()
        assert [r[0] for r in rows] == expected
