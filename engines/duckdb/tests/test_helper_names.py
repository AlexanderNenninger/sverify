"""Generated SQL helper names never collide with a user's column names
(#4312, #4313, #4349): a column named `n` or `rowid` behaves as any other."""

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from sverify._scan import Scan
from sverify.engines.parts import WEIGHT
from sverify.errors import UnsupportedError
from sverify_duckdb import database
from sverify_duckdb.database import Resident
from sverify_duckdb.engine import run
from sverify_duckdb.sink import positions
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
