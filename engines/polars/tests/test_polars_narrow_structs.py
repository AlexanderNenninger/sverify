"""A struct whose fields are narrower than the plan's 64 bits is widened as it is loaded, as a
column and the elements of a list are (#6585)."""

import polars as pl
import pyarrow as pa
import pytest

import sverify as sv
from sverify._state import arrow_of
from sverify.io import Changes, StaticSource
from sverify_polars.engine import Unsupported, conform

NARROW = pa.struct([("x", pa.int32()), ("f", pa.float32()), ("y", pa.string())])
WIDE = pl.Struct({"x": pl.Int64, "f": pl.Float64, "y": pl.String})
ROWS = [{"x": 2**31 - 1, "f": 0.5, "y": "a"}, None, {"x": None, "f": None, "y": None}]


def _loaded(values: list, have: pl.DataType, want: pl.DataType) -> pl.Series:
    df = pl.DataFrame({"c": pl.Series(values, dtype=have)})
    return df.select(conform(pl.col("c"), have, want, "t"))["c"]


@pytest.mark.parametrize("rows", [[], [None], ROWS])
@pytest.mark.parametrize("nested", [False, True])
def test_a_narrow_struct_is_widened_with_its_nulls(rows, nested):
    have: pl.DataType = pl.Struct({"x": pl.Int32, "f": pl.Float32, "y": pl.String})
    want: pl.DataType = WIDE
    if nested:
        have, want = pl.Struct({"s": have}), pl.Struct({"s": want})
        rows = [{"s": r} for r in rows]
    got = _loaded(rows, have, want)
    assert got.dtype == want
    assert got.to_list() == rows


@pytest.mark.parametrize("have", [pl.UInt64(), pl.String()])
def test_a_struct_whose_values_would_change_is_refused(have):
    with pytest.raises(Unsupported, match="the plan expects"):
        _loaded([], pl.Struct({"x": have}), pl.Struct({"x": pl.Int64}))


class _Copied(StaticSource):
    """A source whose rows the pipeline keeps in the engine's store."""

    _vouches = None


@pytest.mark.parametrize("source", [_Copied, StaticSource])
@pytest.mark.parametrize(
    "query",
    [
        "SELECT k, c FROM w WHERE k > 0",
        "SELECT k FROM w WHERE k > 0",
        "SELECT k, count(*) AS n FROM w GROUP BY k",
    ],
    ids=["read", "unread", "group"],
)
def test_a_node_refreshes_over_a_narrow_struct(query, source):
    def data(ks: list[int]) -> pa.Table:
        rows = pa.array([ROWS[k % 3] for k in ks], NARROW)
        return pa.table({"k": pa.array(ks, pa.int64()), "c": rows})

    def rows(node) -> list[str]:
        return sorted(map(str, arrow_of(node._stage.view.state).to_pylist()))

    src = source(data([1, 2, 3]), name="w")
    node = src.pipe(sv.sql(query, name="w"))
    node.refresh(engine="polars")
    src.apply(Changes(inserts=data([4, 5])))
    node.refresh(engine="polars", audit=True)
    src.apply(Changes(deletes=data([1, 3, 4])))
    node.refresh(engine="polars", audit=True)
    fresh = StaticSource(src.table, name="w").pipe(sv.sql(query, name="w"))
    fresh.refresh(engine="polars")
    assert len(rows(node)) == 2
    assert rows(node) == rows(fresh)
