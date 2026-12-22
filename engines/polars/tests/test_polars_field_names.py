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
