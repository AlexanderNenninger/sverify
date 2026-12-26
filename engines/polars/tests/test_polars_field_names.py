"""A field name is a name on Polars, not a selector (#4492, Y47).

Polars reads `*` as every column and `^...$` as a regular expression wherever a
string names a column, so a field called `*` or `^x$` was dropped, doubled or
refused. The plan's read and the native scan take each name whole."""

import ibis
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from sverify._scan import EqualityDelete, Scan
from sverify.engine import connect, plan_json, put_table, run_plan, written_plan
from sverify_polars.scan import lazy_scan

NAMES = ["a.b", "a`b", "*", "^x.*$"]


@pytest.mark.parametrize("name", NAMES)
def test_a_plan_reads_the_columns_it_names_from_a_wider_table(name):
    """The table has a column the plan does not read: Polars selects by name."""
    t = ibis.table({"id": "int64", name: "int64"}, name="t")
    con = connect()
    put_table(con, "t", pa.table({"id": [1, 2], name: [10, 20], "other": [0, 0]}))
    got = run_plan(con, written_plan(plan_json(con, t)), "polars")
    assert got.to_pylist() == [{"id": 1, name: 10}, {"id": 2, name: 20}]


def _field(name: str, i: int) -> pa.Field:
    return pa.field(name, pa.int64(), metadata={"PARQUET:field_id": str(i)})


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("deleted", [False, True], ids=["plain", "equality"])
def test_a_scan_reads_a_column_by_its_whole_name(tmp_path, name, deleted):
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
    got = lazy_scan(scan).collect().rows()
    assert got == ([(1, 10), (3, 30)] if deleted else [(1, 10), (2, 20), (3, 30)])


@pytest.mark.parametrize("name", ["__sverify_file", "__SVERIFY_POS", "__sverify_hit", "file"])
def test_a_scan_reads_a_column_named_like_its_own_helper(tmp_path, name):
    """Beside deleted positions, partition values and an equality delete (#5801)."""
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
    assert lazy_scan(scan).collect().rows() == [(2, 1, "x")]


@pytest.mark.parametrize("name", NAMES)
def test_the_stores_helpers_take_a_name_whole(name):
    from sverify_polars.store import PolarsBackend

    backend = PolarsBackend()
    schema = pa.schema([("id", pa.int64()), (name, pa.int64())])
    frame = backend.frame(pa.table({"id": [1, 1, 2], name: [5, 5, 6]}, schema=schema))
    assert backend.duplicates(frame, schema, [name], 10)[0] == 1
    copies = backend.copies(backend.with_weight(frame, 2), [name])
    assert backend.arrow(copies, pa.schema([(name, pa.int64())])).num_rows == 6
    assert backend.split(frame, name, 5)[0] == 1


@pytest.mark.parametrize("name", NAMES)
def test_the_stores_parts_round_trip_a_name_whole(tmp_path, name):
    from types import SimpleNamespace

    from sverify_polars.store import PolarsBackend

    backend = PolarsBackend()
    schema = pa.schema([("id", pa.int64()), (name, pa.int64())])
    frame = backend.frame(pa.table({"id": [1, 2], name: [5, 6]}, schema=schema))
    backend.write_files(frame, schema, str(tmp_path / "part"))
    part = SimpleNamespace(path=str(tmp_path / "part"))  # all `read` takes of a Part
    back = backend.read([part], schema)  # type: ignore[bad-argument-type]
    assert backend.arrow(back, schema).to_pylist() == [{"id": 1, name: 5}, {"id": 2, name: 6}]
