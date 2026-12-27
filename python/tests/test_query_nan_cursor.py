"""A `from_query` high-water mark over a floating column that holds NaN: NaN is no mark
(`max` skips it, and a restart reads the rows `<=` the mark), so the row is refused (#5754)."""

import pyarrow as pa
import pytest

from sverify.io import from_query


def _source(values, kind=None):
    table = pa.table({"id": pa.array(values, kind or pa.float64()), "v": list(range(len(values)))})
    return from_query(lambda since: table, cursor_on="id", name="q")


def test_a_nan_cursor_value_is_refused_beside_finite_ones():
    with pytest.raises(ValueError, match="1 row.*NaN id"):
        _source([1.0, float("nan"), 3.0]).snapshot()


def test_finite_and_infinite_values_and_integers_are_marks():
    assert _source([1.0, float("inf")]).snapshot().table.num_rows == 2
    assert _source([1, 2, 3], pa.int64()).snapshot().table.num_rows == 3
