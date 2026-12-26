"""Generated SQL helper names never collide with a user's column names
(#4312, #4313, #4349, #5801): a column named `n` or `rowid` behaves as any other."""

from dataclasses import replace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from sverify._scan import Scan
from sverify.engines.parts import WEIGHT
from sverify.errors import UnsupportedError
from sverify_duckdb import database, sink
from sverify_duckdb.database import Resident
from sverify_duckdb.engine import run
from sverify_duckdb.scan import attach_scan, read_scan
from sverify_duckdb.sink import positions, rewrite
from sverify_duckdb.weighted import duplicate_key_rows, duplicate_keys


@pytest.mark.parametrize("col", ["n", "N", "__SVERIFY_N", "__sverify_rid"])
def test_sink_delete_with_a_column_named_like_a_helper(tmp_path, col: str) -> None:
    schema = pa.schema([(col, pa.int64())])
    path = str(tmp_path / "f.parquet")
    pq.write_table(pa.table({col: [0, 2, 2]}, schema=schema), path)
    change = pa.table({col: [0, 2], WEIGHT: pa.array([-1, -1], pa.int64())})
    name = Resident.new_name()
    with database.shared_cursor("test_helper_names") as db:
        db.register("__chg", change)
        db.execute(f'CREATE TABLE main."{name}" AS SELECT * FROM __chg')
        db.unregister("__chg")
    got = positions(Scan((path,), schema), Resident(name, change.schema))
    assert got is not None
    assert got.column("pos").to_pylist() == [0, 1]


TAKEN = [
    *("__sverify_file", "__sverify_pos", "__SVERIFY_POS"),
    *("filename", "FILE_ROW_NUMBER", "file", "FILE"),
]


@pytest.mark.parametrize("by_id", [False, True])
@pytest.mark.parametrize("col", TAKEN)
def test_a_row_is_found_and_deleted_beside_a_column_named_like_its_position(
    tmp_path, monkeypatch, col: str, by_id: bool
) -> None:
    """The first row holds the second's position, so a mix-up deletes the wrong one (#5801).
    Which of two columns of one name DuckDB reads changes from run to run, so the test also
    checks that the scan's view has no two."""
    seen = []

    def attached(scan, db, view, **options):
        drop = attach_scan(scan, db, view, **options)
        got = [c[0] for c in db.execute(f'DESCRIBE "{view}"').fetchall()]
        seen.append((got, [*scan.schema.names, *options["positions"]]))
        return drop

    monkeypatch.setattr(sink, "attach_scan", attached)
    path, new = str(tmp_path / "f.parquet"), str(tmp_path / "new.parquet")
    schema = pa.schema([("id", pa.int64()), (col, pa.int64())])
    ids = [{b"PARQUET:field_id": b"1"}, {b"PARQUET:field_id": b"2"}]
    held = pa.schema([f.with_metadata(i) for f, i in zip(schema, ids, strict=True)])
    rows = pa.table({"id": [1, 2, 3], col: [1, 0, 7]}, schema=held)
    pq.write_table(rows, path)
    scan = Scan((path,), schema, field_ids=(1, 2) if by_id else None)
    change = pa.table({"id": [1], col: [1], WEIGHT: [-1]})
    name = Resident.new_name()
    with database.shared_cursor("test_helper_names") as db:
        db.register("__chg", change)
        db.execute(f'CREATE TABLE main."{name}" AS SELECT * FROM __chg')
        db.unregister("__chg")
    gone = positions(scan, Resident(name, change.schema))
    assert gone is not None and gone.to_pydict() == {"file": [path], "pos": [0]}
    ((got, asked),) = seen
    assert got == asked  # DuckDB renames the second of two
    assert len({c.lower() for c in asked}) == 4
    assert rewrite(path, gone.select(["pos"]), new, {"id": 1, col: 2} if by_id else None) == 2
    left = [{"id": 2, col: 0}, {"id": 3, col: 7}]
    assert pq.read_table(new).to_pylist() == left
    assert read_scan(replace(scan, deleted=gone)).to_pylist() == left


@pytest.mark.parametrize("col", TAKEN)
def test_a_partition_column_named_like_the_files_path(tmp_path, col: str) -> None:
    """Its value is the log's, also where no folder of the path names it (#5801)."""
    path = str(tmp_path / "f.parquet")
    pq.write_table(pa.table({"id": [1, 2]}), path)
    schema = pa.schema([("id", pa.int64()), (col, pa.string())])
    parts = pa.table([pa.array([path]), pa.array(["x"])], names=["the file", col])
    deleted = pa.table({"file": [path], "pos": [0]})
    scan = Scan((path,), schema, partitions=parts, deleted=deleted)
    assert read_scan(scan).to_pylist() == [{"id": 2, col: "x"}]


@pytest.mark.parametrize("key", ["n", "N", "m", "d"])
def test_duplicate_keys_with_a_column_named_like_a_helper(key: str) -> None:
    t = pa.table({key: [1, 1, 2]})
    assert duplicate_keys(t, [key]) == 1
    assert duplicate_keys(t, [key], pa.table({key: [1]})) == 1
    assert duplicate_keys(t, [key], pa.table({key: [2]})) == 0
    assert duplicate_key_rows(t, [key], None, 10).num_rows == 2


PLAN = {
    "relations": [
        {
            "root": {
                "input": {
                    "fetch": {
                        "input": {
                            "read": {
                                "baseSchema": {
                                    "names": ["rowid", "x"],
                                    "struct": {
                                        "types": [
                                            {"i64": {"nullability": "NULLABILITY_REQUIRED"}},
                                            {"string": {"nullability": "NULLABILITY_REQUIRED"}},
                                        ]
                                    },
                                },
                                "namedTable": {"names": ["t"]},
                            }
                        },
                        "count": "1",
                    }
                },
                "names": ["rowid", "x"],
            }
        }
    ]
}


@pytest.mark.parametrize("col", ["rowid", "ROWID"])
def test_fetch_with_a_column_named_rowid(col: str) -> None:
    t = pa.table({col: [2, 1], "x": ["first", "second"]})
    with pytest.raises(UnsupportedError, match="column named rowid"):
        run(PLAN, {"t": t})


def test_a_rowid_column_is_an_ordinary_one_where_no_row_order_is_read() -> None:
    """The refusal is for a plan that numbers the rows, not for any plan that
    names the column (DuckDB's own `test_row_id.test` queries)."""
    import json

    import ibis

    from sverify.ibis_substrait import to_substrait

    t = ibis.table({"rowid": "int64", "x": "string"}, name="t")
    plan = json.dumps(to_substrait(t.select("rowid")))
    data = pa.table({"rowid": [2, 1], "x": ["first", "second"]})
    assert run(plan, {"t": data}).column("rowid").to_pylist() == [2, 1]


def test_exported_sql_refuses_a_rowid_column_where_the_plan_numbers_rows() -> None:
    """`to_sql` does not read the data, so the writer refuses the declared
    column itself (#4349): `rowid` in the SELECT would be the user's values."""
    from sverify.engines.plan import to_sql
    from sverify_duckdb.dialect import DUCKDB

    with pytest.raises(UnsupportedError, match="column named rowid"):
        to_sql(PLAN, DUCKDB, rows="sequence")
