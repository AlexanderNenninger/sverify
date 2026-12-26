"""A field name is a name on Spark, not a path or a quoted string (#4492, Y30).

Spark reads `a.b` as field `b` of `a`, and a backtick in a quoted name ends it.
The native scan, the equality-delete join and the store's helpers take each
name whole."""

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from spark_session import session
from sverify._scan import EqualityDelete, Scan

NAMES = ["a.b", "a`b", "*", "^x.*$"]


def _field(name: str, i: int) -> pa.Field:
    return pa.field(name, pa.int64(), metadata={"PARQUET:field_id": str(i)})


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("deleted", [False, True], ids=["plain", "equality"])
def test_a_scan_reads_a_column_by_its_whole_name(tmp_path, name, deleted):
    from sverify_spark.scan import spark_scan

    data, gone = tmp_path / "data.parquet", tmp_path / "gone.parquet"
    schema = pa.schema([_field("id", 1), _field(name, 2)])
    pq.write_table(pa.table({"id": [1, 2, 3], name: [10, 20, 30]}, schema=schema), data)
    pq.write_table(pa.table({name: [20]}, schema=pa.schema([_field(name, 2)])), gone)
    scan = Scan(
        (str(data),),
        pa.schema([("id", pa.int64()), (name, pa.int64())]),
        field_ids=(1, 2),
        equality=(EqualityDelete(str(gone), (2,), (name,), (str(data),)),) if deleted else (),
    )
    rows = sorted(tuple(r) for r in spark_scan(session(), scan).collect())
    assert rows == ([(1, 10), (3, 30)] if deleted else [(1, 10), (2, 20), (3, 30)])


@pytest.mark.parametrize("name", NAMES)
def test_the_stores_helpers_take_a_name_whole(name):
    from sverify_spark.store import SparkBackend

    backend = SparkBackend(session())
    schema = pa.schema([("id", pa.int64()), (name, pa.int64())])
    frame = backend.frame(pa.table({"id": [1, 1, 2], name: [5, 5, 6]}, schema=schema))
    assert backend.duplicates(frame, schema, [name], 10)[0] == 1
    copies = backend.copies(backend.with_weight(frame, 2), [name])
    assert backend.arrow(copies, pa.schema([(name, pa.int64())])).num_rows == 6


@pytest.mark.parametrize("name", ["__sverify_file", "__SVERIFY_POS", "__sverify_hit", "file"])
def test_a_scan_reads_a_column_named_like_its_own_helper(tmp_path, name):
    """Beside deleted positions, partition values and an equality delete (#5801)."""
    from sverify_spark.scan import spark_scan

    data, gone = str(tmp_path / "data.parquet"), str(tmp_path / "gone.parquet")
    schema = pa.schema([_field("id", 1), _field(name, 2)])
    pq.write_table(pa.table({"id": [1, 2, 3], name: [2, 1, 0]}, schema=schema), data)
    pq.write_table(pa.table({name: [0]}, schema=pa.schema([_field(name, 2)])), gone)
    scan = Scan(
        (data,),
        pa.schema([("id", pa.int64()), (name, pa.int64()), ("p", pa.string())]),
        field_ids=(1, 2, 3),
        deleted=pa.table({"file": [data], "pos": [0]}),
        partitions=pa.table({"path": [data], "p": ["x"]}),
        equality=(EqualityDelete(gone, (2,), (name,), (data,)),),
    )
    assert [tuple(r) for r in spark_scan(session(), scan).collect()] == [(2, 1, "x")]
