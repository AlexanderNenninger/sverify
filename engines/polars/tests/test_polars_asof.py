"""Polars's as-of join rests on the translation's sort (#3824, ruling 424 G8).

With `by` columns Polars's `join_asof` checks no sortedness: sides in another
order give other rows and no error (polars-join-asof). `Translator.asof_join`
sorts both sides by the `on` column in the reference's order. These tests run
the translation on the in-memory and the streaming engine over sides given
ascending, descending and shuffled, with `by` and without, with NULL times on
both sides and, for doubles, NaN, both zeros and the infinities, and compare
with `Rel.eval`. They fail when either sort is taken out: with `by` the rows
differ, and without `by` Polars raises."""

import json
import random

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify._lean_eval import inline_tables, lean_rows, lean_values
from sverify.engine import written_plan
from sverify.ibis_substrait import to_substrait_json
from sverify.testing import canonical
from sverify_polars import engine as polars_engine

NAN, INF = float("nan"), float("inf")

# Rows `(k, t, id)` and `(k, t, v)`. No two right rows share a time, so the
# result is determined with `by` and without it.
SIDES = {
    "int64": (
        [(1, 6, 0), (1, 5, 1), (2, 4, 2), (1, 5, 3), (1, None, 4), (2, 1, 5), (None, 3, 6),
         (2, None, 7), (1, 9, 8), (2, 0, 9)],
        [(1, 5, 100), (2, 3, 101), (1, 2, 102), (1, None, 103), (2, 0, 104), (None, 7, 105),
         (1, 1, 106), (2, None, 107), (2, 8, 108)],
    ),
    "float64": (
        [(1, NAN, 0), (1, -0.0, 1), (1, 0.0, 2), (1, 1.5, 3), (1, None, 4), (2, INF, 5),
         (2, -1.0, 6), (2, -INF, 7), (None, 2.0, 8)],
        [(1, NAN, 100), (1, 0.0, 101), (1, -2.5, 102), (1, None, 103), (2, 1e308, 104),
         (2, -INF, 105), (2, None, 106), (None, 1.0, 107)],
    ),
}  # fmt: skip


def _key(row):
    """A sort key on a row's time: NULLs first, NaN last."""
    t = row[1]
    return (0, 0.0) if t is None else (2, 0.0) if t != t else (1, t)


ORDERS = {
    "ascending": lambda rows: sorted(rows, key=_key),
    "descending": lambda rows: sorted(rows, key=_key, reverse=True),
    "shuffled": lambda rows: random.Random(3824).sample(rows, len(rows)),
}


def _table(rows, kind, last):
    schema = pa.schema([("k", pa.int64()), ("t", getattr(pa, kind)()), (last, pa.int64())])
    return pa.table(
        {n: [r[i] for r in rows] for i, n in enumerate(("k", "t", last))}, schema=schema
    )


@pytest.mark.parametrize("collector", ["in-memory", "streaming"])
@pytest.mark.parametrize("order", ORDERS)
@pytest.mark.parametrize("by", ["k", ()], ids=["by", "no by"])
@pytest.mark.parametrize("how", ["left", "inner"])
@pytest.mark.parametrize("kind", SIDES)
def test_the_join_gives_the_references_rows_whatever_order_its_sides_come_in(
    collector, order, by, how, kind
):
    left, right = (ORDERS[order](rows) for rows in SIDES[kind])
    lt = ibis.table({"k": "int64", "t": kind, "id": "int64"}, name="l")
    rt = ibis.table({"k": "int64", "t": kind, "v": "int64"}, name="r")
    plan = to_substrait_json(sv.asof_join(lt, rt, on="t", by=by, how=how))
    tables = {"l": _table(left, kind, "id"), "r": _table(right, kind, "v")}
    lf = polars_engine.to_lazy(written_plan(plan), tables)
    assert "ASOF JOIN" in lf.explain()
    got = lf.collect(engine=collector, optimizations=polars_engine._OPTIMIZATIONS).rows()
    # `lean_rows` reads no doubles; `lean_values` reads them as printed.
    read = lean_values if kind == "float64" else lean_rows
    expected = read(json.dumps(inline_tables(json.loads(plan), {"l": left, "r": right})))
    assert canonical(got) == canonical(expected)
