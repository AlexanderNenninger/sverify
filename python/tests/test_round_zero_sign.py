"""The zero sign of `round(x, d)` (D75): a zero stays as it is, and a negative
value that rounds to zero gives IEEE's `-0.0`, as `round(x)` does
(`round_zero_sign`, `FloatCode.roundTo`). On each engine, sverify's run of
`round(x, d)` is the reference's `eval`, the zero's sign included, at the probe's
inputs (`engines/*/facts`: duckdb-round-digits-2, polars-round). Spark's is
`engines/spark/tests/test_negzero_spark.py`'s."""

from __future__ import annotations

import json
import math

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify._lean_eval import inline_tables, lean_values
from sverify.engines import ENGINES
from sverify.ibis_substrait import to_substrait_json

XS = [-0.0, 0.0, -0.004, 0.004, -4.0, 4.0, -0.4, -42.0]


def _signed(vs: list) -> list:
    return [None if v is None else (v, math.copysign(1.0, v)) for v in vs]


def _skip(engine: str, d: int) -> str | None:
    if engine == "polars" and d < 0:
        return "Polars rounds to no negative digits: refused (polars-round-digits)"
    return None


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("d", [2, 0, -1, -308, -309, -1000])
def test_round_to_digits_gives_the_references_zero(engine, d):
    if (why := _skip(engine, d)) is not None:
        pytest.skip(why)
    t = ibis.table({"x": "float64"}, name="t")
    query = t.select(r=t.x.round(d))
    plan = json.loads(to_substrait_json(query))
    want = [r[0] for r in lean_values(json.dumps(inline_tables(plan, {"t": [(x,) for x in XS]})))]
    con = sv.connect(engine)
    con.put("t", pa.table({"x": pa.array(XS, pa.float64())}))
    got = sv.verify(query, counterexamples=0).run(con, engine, unverified=True)
    have = got.column("r").to_pylist()
    rows = sorted(zip(XS, _signed(have), strict=True), key=repr)
    ref = sorted(zip(XS, _signed(want), strict=True), key=repr)
    assert rows == ref, (engine, d)


def test_the_reference_keeps_a_zero_and_gives_zero_for_a_value_that_rounds_to_it():
    """`eval` at G1's inputs: `round(-0.0, 2)`, `round(-0.004, 2)` and `round(-4.0, -1)`
    are `-0.0` (D75); where `10^|d|` is infinite every finite input is `0.0`,
    `round(-0.0, -309)` and `round(-42.0, -1000)` among them (E3)."""
    t = ibis.table({"x": "float64"}, name="t")
    for d, x, sign in [(2, -0.0, -1.0), (2, -0.004, -1.0), (-1, -4.0, -1.0), (2, 0.0, 1.0),
                       (-308, -0.0, -1.0), (-309, -0.0, 1.0), (-1000, -42.0, 1.0)]:  # fmt: skip
        plan = json.loads(to_substrait_json(t.select(r=t.x.round(d))))
        (r,) = lean_values(json.dumps(inline_tables(plan, {"t": [(x,)]})))
        assert r[0] == 0.0 and math.copysign(1.0, r[0]) == sign, (d, x, r)
