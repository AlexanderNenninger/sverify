"""A window MIN or MAX of an integer column cast to double is a double, as
`Lean` reads it (#4356, U8): the cast is not dropped."""

import json

import ibis
import pyarrow as pa
import pytest

from sverify.ibis_substrait import to_substrait
from sverify_polars.engine import run

T = ibis.table({"id": "int64"}, name="t")


@pytest.mark.parametrize("fn", ["min", "max"])
def test_the_extremum_of_a_cast_column_is_a_double(fn: str) -> None:
    w = ibis.window(order_by=T.id, rows=(None, 0))
    e = getattr(T.id.cast("float64"), fn)().over(w)
    plan = json.dumps(to_substrait(T.select(id=T.id, s=e)))
    out = run(plan, {"t": pa.table({"id": pa.array([3, 1, 2], pa.int64())})})
    assert out.schema.field("s").type == pa.float64()
    assert out.column("s").to_pylist() == ([1.0, 1.0, 1.0] if fn == "min" else [1.0, 2.0, 3.0])
