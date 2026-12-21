"""DuckDB's weighted-table helpers number the rows in a temporary column: a
user column of the same name keeps its values, and the helpers give the
answers they give without it (#4322)."""

import pyarrow as pa

from sverify_duckdb import weighted as w

ROW = "__sverify_row"


def test_a_user_column_named_as_the_row_number_is_kept():
    z = pa.table({ROW: [9, 9, 4], "x": [1, 1, 2], "__weight": pa.array([1, 2, -1], pa.int64())})
    assert w.grouped(z).to_pylist() == [
        {ROW: 9, "x": 1, "__weight": 3},
        {ROW: 4, "x": 2, "__weight": -1},
    ]
    rows = pa.table({ROW: [4, 5], "x": [2, 2]})
    assert w.weights_in(z, rows).to_pylist() == [-1, 0]
    hit, rest = w.split_matching(z.drop_columns(["__weight"]), rows)
    assert hit.to_pylist() == [{ROW: 4, "x": 2}]
    assert rest.num_rows == 2
    assert w.key_counts(z, [ROW]) == [3, 3, -1]
    assert w.key_indices(z, [ROW], pa.table({ROW: [4]})).to_pylist() == [2]
    table = pa.table({ROW: [4], "x": [2]})
    change = pa.table({ROW: [4, 4], "x": [2, 2], "__weight": pa.array([-1, -1], pa.int64())})
    assert w.missing(table, change).to_pylist() == [{ROW: 4, "x": 2, "__weight": 1}]
