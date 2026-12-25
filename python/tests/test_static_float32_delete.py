"""A `StaticSource` applies a change only with values its columns hold: a delete
of 16777217.0 does not delete the float32 16777216.0 (G38, #5698)."""

from __future__ import annotations

import pyarrow as pa
import pytest

from sverify.io import Changes, StaticSource

ROWS = pa.table({"x": pa.array([16777216.0, 1.0], pa.float32())})


@pytest.mark.parametrize(
    "deletes",
    [pa.table({"x": pa.array([16777217.0], pa.float64())})],
    ids=["an Arrow float64"],
)
@pytest.mark.parametrize("what", ["deletes", "inserts"])
def test_a_value_float32_cannot_hold_is_refused(deletes: object, what: str) -> None:
    source = StaticSource(ROWS, name="src")
    with pytest.raises(ValueError, match="does not fit"):
        source.apply(Changes(**{what: deletes}))
    assert source.table.equals(ROWS)
    assert source.version == 0


def test_a_value_float32_holds_is_deleted() -> None:
    source = StaticSource(ROWS, name="src")
    source.apply(Changes(deletes=pa.table({"x": pa.array([16777216.0], pa.float64())})))
    assert source.table["x"].to_pylist() == [1.0]


def test_a_tuple_is_read_as_before() -> None:
    source = StaticSource(ROWS, name="src")
    source.apply(Changes(inserts=[(0.1,)]))
    assert len(source.table) == 3


def test_a_tuple_deletes_the_row_it_names() -> None:
    source = StaticSource(pa.table({"x": pa.array([0.1, 1.0], pa.float32())}), name="src")
    source.apply(Changes(deletes=[(0.1,)]))
    assert source.table["x"].to_pylist() == [1.0]


def test_a_string_column_is_cast_as_before() -> None:
    source = StaticSource(ROWS, name="src")
    source.apply(Changes(inserts=pa.table({"x": ["1.5"]})))
    assert source.table["x"].to_pylist() == [16777216.0, 1.0, 1.5]
