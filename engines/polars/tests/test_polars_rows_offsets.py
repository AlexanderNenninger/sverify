"""A ROWS frame offset near 2⁶³ reaches the partition's end, not past 2⁶³ (#4359,
U9): `g + offset` wrapped to a negative position."""

import json

import ibis
import pyarrow as pa
import pytest

from sverify.ibis_substrait import to_substrait
from sverify_polars.engine import run

T = ibis.table({"id": "int64", "x": "int64"}, name="t")
DATA = pa.table({"id": [1, 2, 3], "x": [10, 20, 30]})


@pytest.mark.parametrize("offset", [2**63 - 1, 2**63 - 2, 2**62, 2**62 + 1])
def test_a_following_offset_past_the_partition_reaches_its_end(offset: int) -> None:
    w = ibis.window(order_by=T.id, rows=(0, offset))
    plan = json.dumps(to_substrait(T.select(s=T.x.sum().over(w))))
    assert run(plan, {"t": DATA}).column("s").to_pylist() == [60, 50, 30]


@pytest.mark.parametrize("offset", [2**63 - 1, 2**62 + 1])
def test_a_preceding_offset_past_the_partition_reaches_its_start(offset: int) -> None:
    w = ibis.window(order_by=T.id, rows=(-offset, 0))
    plan = json.dumps(to_substrait(T.select(s=T.x.sum().over(w))))
    assert run(plan, {"t": DATA}).column("s").to_pylist() == [10, 30, 60]
