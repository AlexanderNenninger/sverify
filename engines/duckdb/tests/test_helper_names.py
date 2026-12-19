"""Generated SQL helper names never collide with a user's column names
(#4312, #4313, #4349): a column named `n` or `rowid` behaves as any other."""

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from sverify import _duckdb
from sverify._scan import Resident, Scan
from sverify.errors import UnsupportedError
from sverify.profiles import WEIGHT
from sverify_duckdb.engine import run
from sverify_duckdb.sink import positions
from sverify_duckdb.weighted import duplicate_key_rows, duplicate_keys


def test_sink_delete_with_a_column_named_n(tmp_path) -> None:
    schema = pa.schema([("n", pa.int64())])
    path = str(tmp_path / "f.parquet")
    pq.write_table(pa.table({"n": [0, 2, 2]}, schema=schema), path)
    change = pa.table({"n": [0, 2], WEIGHT: pa.array([-1, -1], pa.int64())})
    name = Resident.new_name()
    with _duckdb.shared_cursor("test_helper_names") as db:
        db.register("__chg", change)
        db.execute(f'CREATE TABLE main."{name}" AS SELECT * FROM __chg')
        db.unregister("__chg")
    got = positions(Scan((path,), schema), Resident(name, change.schema))
    assert got is not None
    assert got.column("pos").to_pylist() == [0, 1]


@pytest.mark.parametrize("key", ["n", "m", "d"])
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


def test_fetch_with_a_column_named_rowid() -> None:
    t = pa.table({"rowid": [2, 1], "x": ["first", "second"]})
    with pytest.raises(UnsupportedError, match="column named rowid"):
        run(PLAN, {"t": t})
