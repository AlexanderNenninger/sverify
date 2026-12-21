"""A window aggregate of a literal keeps its argument: COUNT of a constant is
the frame's width, and the other aggregates of a literal are refused rather
than answered with the width (#4356)."""

import json

import ibis
import pyarrow as pa
import pytest

from sverify.errors import UnsupportedError
from sverify.ibis_substrait import to_substrait
from sverify_polars.engine import run

T = ibis.table({"id": "int64"}, name="t")
ROWS = {"t": pa.table({"id": [1, 2]})}


def _run(fn: str, literal: dict) -> list[int | None]:
    w = ibis.window(order_by=T.id, rows=(None, 0))
    plan = to_substrait(T.select(id=T.id, s=getattr(T.id, fn)().over(w)))

    def walk(o: object) -> None:
        if isinstance(o, dict):
            if "windowFunction" in o:
                o["windowFunction"]["arguments"] = [{"value": {"literal": literal}}]
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(plan)
    return run(json.dumps(plan), ROWS).column("s").to_pylist()


def test_count_of_a_constant_is_the_frames_width() -> None:
    assert _run("count", {"i64": "7"}) == [1, 2]


@pytest.mark.parametrize("fn", ["sum", "min", "max"])
def test_other_aggregates_of_a_literal_are_refused(fn: str) -> None:
    with pytest.raises(UnsupportedError, match="of a literal"):
        _run(fn, {"i64": "2"})
