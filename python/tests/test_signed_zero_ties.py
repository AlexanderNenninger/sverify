"""`-0.0` and `0.0` are one value where values are compared (D31, #4441):
`DENSE_RANK` counts them as one rank (W1) and `MODE` as one value (W2), as
`RANK` and DuckDB already did."""

import json

import ibis

from sverify._lean_eval import inline_tables, lean_values
from sverify.ibis_substrait import to_substrait

T = ibis.table({"x": "float64"}, name="t")


def values(expr, xs) -> list[tuple]:
    plan = json.loads(json.dumps(to_substrait(expr)))
    return lean_values(json.dumps(inline_tables(plan, {"t": [(x,) for x in xs]})))


def test_dense_rank_counts_the_two_zeros_as_one_rank():
    """W1: `1.0` after `-0.0` and `0.0` had dense rank 2 (0-based), where its
    rank and DuckDB's dense rank are 1."""
    expr = T.mutate(r=ibis.dense_rank().over(order_by=T.x)).order_by("x")
    assert [r for _, r in values(expr, [-0.0, 0.0, 1.0])] == [0, 0, 1]


def test_mode_counts_the_two_zeros_as_one_value():
    """W2: two `-0.0` and two `0.0` lost to three `1.0`. DuckDB gives a zero."""
    ((m,),) = values(T.aggregate(m=T.x.mode()), [-0.0, -0.0, 0.0, 0.0, 1.0, 1.0, 1.0])
    assert m == 0.0
