"""Spark's ordered `first`, `last` and `array_agg`, a named exception (#2824 S6):
the writer sorts the collected rows with `array_sort` and a comparator, and no
Lean theorem covers that sort. This runs it on Spark against the reference over
the sort keys' edge classes. Where no two rows tie, the reference allows one
result; where rows tie, the result must be one it allows. A key that holds a list
is refused (#3004)."""

from __future__ import annotations

import datetime as dt
import json
import math
import random
from decimal import Decimal

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify._lean_eval import inline_tables, lean_rows
from sverify.engine import connect, plan_json, put_table, run_plan, written_plan

#: Each key type's edge values, no two equal in the reference's order.
KEYS = {
    "float64": (pa.float64(), [None, -math.inf, -1.5, -0.0, 5e-324, 1.5, math.inf, math.nan]),
    "int64": (pa.int64(), [None, -(2**63), -1, 0, 1, 2**63 - 1]),
    "string": (pa.string(), [None, "", "A", "a", "a ", "aa", "é", "￿", "\U0001f600"]),
    "boolean": (pa.bool_(), [None, False, True]),
    "decimal(38, 2)": (
        pa.decimal128(38, 2),
        [None, Decimal("-" + "9" * 36 + ".99"), Decimal("-0.01"), Decimal("0.00"),
         Decimal("9" * 36 + ".99")],
    ),
    "date": (pa.date32(), [None, dt.date(1, 1, 1), dt.date(1969, 12, 31), dt.date(9999, 12, 31)]),
    "timestamp": (
        pa.timestamp("us"),
        [None, dt.datetime(1, 1, 1), dt.datetime(1969, 12, 31, 23, 59, 59, 999999),
         dt.datetime(1970, 1, 1), dt.datetime(9999, 12, 31, 23, 59, 59, 999999)],
    ),
}  # fmt: skip


def _agree(spark, types: dict[str, str], arrow: dict, rows: list[tuple], build) -> None:
    t = ibis.table(types, name="t")
    con = connect()
    put_table(con, "t", pa.table({c: pa.array([r[i] for r in rows], arrow[c])
                                  for i, c in enumerate(types)}))  # fmt: skip
    plan = written_plan(plan_json(con, build(t)))
    lean = lean_rows(json.dumps(inline_tables(json.loads(plan), {"t": rows})))
    got = [tuple(r.values()) for r in run_plan(con, plan, spark).to_pylist()]
    assert repr(got) == repr(list(lean))


def _picks(t, order):
    return t.aggregate(
        f=t.x.first(order_by=order), l=t.x.last(order_by=order), a=t.x.collect(order_by=order)
    )


@pytest.mark.parametrize("nulls_first", [True, False])
@pytest.mark.parametrize("descending", [False, True])
@pytest.mark.parametrize("kind", list(KEYS))
def test_one_key(spark, kind, descending, nulls_first) -> None:
    arrow_type, keys = KEYS[kind]
    rng = random.Random(2824)
    for _ in range(3):
        rows = [(f"v{i}", k) for i, k in enumerate(keys)]
        rng.shuffle(rows)

        def order(t):
            key = t.k.desc if descending else t.k.asc
            return key(nulls_first=nulls_first)

        _agree(
            spark,
            {"x": "string", "k": kind},
            {"x": pa.string(), "k": arrow_type},
            rows,
            lambda t: _picks(t, order(t)),
        )


@pytest.mark.parametrize("nulls_first", [True, False])
@pytest.mark.parametrize("descending", [False, True])
def test_a_tie_of_the_first_key_goes_to_the_second(spark, descending, nulls_first) -> None:
    """`-0.0` and `0.0` tie, NaN ties NaN and NULL ties NULL; the second key,
    unique and the other way round, breaks each tie. NULL values are skipped."""
    first = [None, None, -0.0, 0.0, math.nan, math.nan, 1.0, 1.0]
    rows = [(None if i % 5 == 4 else f"v{i}", k, i) for i, k in enumerate(first)]
    random.Random(7).shuffle(rows)

    def build(t):
        key = t.k.desc if descending else t.k.asc
        second = t.j.asc() if descending else t.j.desc()
        return _picks(t, [key(nulls_first=nulls_first), second])

    _agree(
        spark,
        {"x": "string", "k": "float64", "j": "int64"},
        {"x": pa.string(), "k": pa.float64(), "j": pa.int64()},
        rows,
        build,
    )


@pytest.mark.parametrize("descending", [False, True])
def test_many_groups_of_many_rows(spark, descending) -> None:
    """Groups of up to a few hundred rows: past the sizes a sort handles by
    insertion alone."""
    rng = random.Random(2824)
    pool = [None, -math.inf, -1.0, -0.0, 0.0, 1.0, math.inf, math.nan]
    sizes = [1, 2, 31, 32, 33, 64, 300]
    ids = iter(range(sum(sizes)))
    rows = []
    for g, size in enumerate(sizes):
        for _ in range(size):
            j = next(ids)
            rows.append((g, None if j % 7 == 3 else f"v{j}", rng.choice(pool), j))
    rng.shuffle(rows)

    def build(t):
        key = t.k.desc() if descending else t.k.asc()
        return t.group_by("g").aggregate(
            f=t.x.first(order_by=[key, t.j]),
            l=t.x.last(order_by=[key, t.j]),
            a=t.x.collect(order_by=[key, t.j]),
        )

    t = ibis.table({"g": "int64", "x": "string", "k": "float64", "j": "int64"}, name="t")
    con = connect()
    arrow = [pa.int64(), pa.string(), pa.float64(), pa.int64()]
    put_table(con, "t", pa.table({c: pa.array([r[i] for r in rows], arrow[i])
                                  for i, c in enumerate("gxkj")}))  # fmt: skip
    plan = written_plan(plan_json(con, build(t)))
    lean = lean_rows(json.dumps(inline_tables(json.loads(plan), {"t": rows})))
    got = [tuple(r.values()) for r in run_plan(con, plan, spark).to_pylist()]
    assert sorted(map(repr, got)) == sorted(map(repr, lean))


@pytest.mark.parametrize("nulls_first", [True, False])
@pytest.mark.parametrize("descending", [False, True])
def test_a_float32_key(spark, descending, nulls_first) -> None:
    rows = [(f"v{i}", k) for i, k in enumerate([None, -math.inf, -0.0, 1.5, math.inf, math.nan])]
    random.Random(2824).shuffle(rows)

    def order(t):
        key = t.k.desc if descending else t.k.asc
        return key(nulls_first=nulls_first)

    _agree(
        spark,
        {"x": "string", "k": "float32"},
        {"x": pa.string(), "k": pa.float32()},
        rows,
        lambda t: _picks(t, order(t)),
    )


def test_a_single_row_and_a_group_of_null_values(spark) -> None:
    """Group 1 is one row; group 2 has no value to pick: NULL for each."""
    rows = [(1, "only", 1), (2, None, 1), (2, None, 2)]

    def build(t):
        return t.group_by("g").aggregate(
            f=t.x.first(order_by=t.k), l=t.x.last(order_by=t.k), a=t.x.collect(order_by=t.k)
        )

    t = ibis.table({"g": "int64", "x": "string", "k": "int64"}, name="t")
    con = connect()
    arrow = [pa.int64(), pa.string(), pa.int64()]
    put_table(con, "t", pa.table({c: pa.array([r[i] for r in rows], arrow[i])
                                  for i, c in enumerate("gxk")}))  # fmt: skip
    plan = written_plan(plan_json(con, build(t)))
    lean = lean_rows(json.dumps(inline_tables(json.loads(plan), {"t": rows})))
    got = [tuple(r.values()) for r in run_plan(con, plan, spark).to_pylist()]
    assert sorted(map(repr, got)) == sorted(map(repr, lean))
    assert (2, None, None, None) in got


@pytest.mark.parametrize("descending", [False, True])
def test_rows_that_tie_on_every_key(spark, descending) -> None:
    """The reference allows any order of tied rows: each block of ties holds its
    values in some order, and `first` and `last` take a value of the end blocks.
    `-0.0` ties `0.0`, NaN ties NaN and NULL ties NULL."""
    blocks = [[-1.0, -1.0], [-0.0, 0.0, -0.0], [math.nan, math.nan], [None, None]]
    rows = [(f"v{b}{i}", k) for b, keys in enumerate(blocks) for i, k in enumerate(keys)]
    random.Random(2824).shuffle(rows)
    # NULLs last in both directions.
    order = [0, 1, 2] if not descending else [2, 1, 0]
    want = [{f"v{b}{i}" for i in range(len(blocks[b]))} for b in [*order, 3]]

    def build(t):
        key = t.k.desc if descending else t.k.asc
        return _picks(t, key(nulls_first=False))

    t = ibis.table({"x": "string", "k": "float64"}, name="t")
    con = connect()
    put_table(con, "t", pa.table({"x": [r[0] for r in rows],
                                  "k": pa.array([r[1] for r in rows], pa.float64())}))  # fmt: skip
    plan = written_plan(plan_json(con, build(t)))
    ((first, last, got),) = [tuple(r.values()) for r in run_plan(con, plan, spark).to_pylist()]
    assert first in want[0] and last in want[-1]
    at = 0
    for block in want:
        assert sorted(got[at : at + len(block)]) == sorted(block)
        at += len(block)
    assert at == len(got)


def test_several_keys_of_mixed_directions(spark) -> None:
    rows = [
        (f"v{i}{j}{n}", a, b, n)
        for n, (i, j) in enumerate((i, j) for i in range(4) for j in range(3))
        for a in [[None, "a", "aa", "é"][i]]
        for b in [[None, -1, 1][j]]
    ]
    random.Random(2824).shuffle(rows)
    _agree(
        spark,
        {"x": "string", "a": "string", "b": "int64", "n": "int64"},
        {"x": pa.string(), "a": pa.string(), "b": pa.int64(), "n": pa.int64()},
        rows,
        lambda t: _picks(t, [t.a.desc(nulls_first=True), t.b.asc(nulls_first=False), t.n.desc()]),
    )


@pytest.mark.parametrize("verb", ["first", "last", "collect"])
def test_a_list_key_is_refused(spark, verb) -> None:
    """Spark orders a NULL element lowest (spark-list-order), the reference
    greatest, so the writer refuses the key (#3004)."""
    t = ibis.table({"x": "string", "k": "array<int64>"}, name="t")
    query = t.aggregate(o=getattr(t.x, verb)(order_by=t.k))
    with pytest.raises(sv.errors.UnsupportedError, match="#3004"):
        sv.verify(query, counterexamples=0).to_sql("spark")
