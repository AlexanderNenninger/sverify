"""Weighted tables (`sverify._weighted`): rows are equal as the model compares
them (`row_key`), whatever their Arrow types, and values come back unchanged."""

import math
from datetime import timedelta
from decimal import Decimal

import pyarrow as pa
import pytest

from sverify._weighted import (
    WEIGHT,
    beyond_rounding,
    expanded,
    negated,
    one_pair,
    weighted,
)
from sverify.incremental import _apply_change, arrow_rows, row_key, snapshot_diff
from sverify_duckdb.weighted import consolidated, duplicate_keys


def z(rows: list[tuple], weights: list[int], schema: pa.Schema) -> pa.Table:
    t = pa.Table.from_pylist([dict(zip(schema.names, r, strict=True)) for r in rows], schema=schema)
    return t.append_column(WEIGHT, pa.array(weights, pa.int64()))


def pairs(t: pa.Table) -> list[tuple]:
    return [(r[:-1], r[-1]) for r in arrow_rows(t)]


DOUBLE = pa.schema([("x", pa.float64())])


def test_one_nan_and_one_zero():
    nan = float("nan")
    out = pairs(consolidated(z([(nan,), (nan,), (-0.0,), (0.0,), (1.0,)], [1, 1, 1, 1, 1], DOUBLE)))
    assert [(row_key(r), w) for r, w in out] == [(("NaN",), 2), ((0.0,), 2), ((1.0,), 1)]
    # The first row's value is kept: -0.0, not 0.0.
    assert math.copysign(1, out[1][0][0]) == -1


def test_weights_cancel_and_order_is_first_occurrence():
    s = pa.schema([("a", pa.int64()), ("b", pa.string())])
    t = z([(2, "b"), (1, None), (2, "b"), (1, None), (3, "c")], [1, 1, 1, -1, -2], s)
    assert pairs(consolidated(t)) == [((2, "b"), 2), ((3, "c"), -2)]


def test_lists_structs_and_types_round_trip():
    s = pa.schema(
        [
            ("l", pa.list_(pa.int64())),
            ("s", pa.struct([("k", pa.string())])),
            ("d", pa.decimal128(10, 2)),
            ("dur", pa.duration("us")),
            ("ts", pa.timestamp("us", tz="Europe/Berlin")),
        ]
    )
    row = ([1, None], {"k": "x"}, Decimal("1.25"), timedelta(seconds=3), None)
    out = consolidated(z([row, row], [1, 2], s))
    assert out.schema == pa.schema([*s, pa.field(WEIGHT, pa.int64())])
    assert pairs(out) == [(row, 3)]


def test_no_columns():
    t = pa.table({WEIGHT: pa.array([1, 2], pa.int64())})
    assert consolidated(t).column(WEIGHT).to_pylist() == [3]
    assert consolidated(weighted(pa.table({}), 1)).num_rows == 0


def test_expanded():
    s = pa.schema([("a", pa.int64())])
    assert arrow_rows(expanded(z([(1,), (2,), (3,)], [2, 0, 1], s))) == [(1,), (1,), (3,)]
    with pytest.raises(ValueError):
        expanded(z([(1,)], [-1], s))


def test_expanded_repeats_rows_as_the_sql_did():
    """`expanded` in pyarrow (ruling 403, C-1) gives what DuckDB's
    `SELECT row FROM idx, range(weight) ORDER BY 1` gave: the same rows, each
    as many times, in the same order, values bit for bit (`-0.0`, a NaN
    payload, NULLs, lists)."""
    import struct

    import duckdb

    payload = struct.unpack("<d", struct.pack("<Q", 0x7FF8000000000123))[0]
    rows = pa.table(
        {
            "x": [1.0, -0.0, math.nan, payload, None, 2.5],
            "l": [[1], [2, 3], None, [], [4], [5]],
            WEIGHT: pa.array([2, 0, 3, 1, 1, 4], pa.int64()),
        }
    )
    idx = pa.table({"i": pa.array(range(rows.num_rows), pa.int64()), "w": rows.column(WEIGHT)})
    con = duckdb.connect()
    con.register("idx", idx)
    take = con.sql("SELECT i FROM idx, range(w) ORDER BY 1").to_arrow_table().column("i")
    want = rows.drop_columns([WEIGHT]).take(take)
    got = expanded(rows)
    assert got.schema == want.schema
    assert got.column("l").to_pylist() == want.column("l").to_pylist()

    def bits(t: pa.Table) -> list[bytes | None]:
        return [None if v is None else struct.pack("<d", v) for v in t.column("x").to_pylist()]

    assert bits(got) == bits(want)


def test_snapshot_diff_is_the_bag_difference():
    old = pa.table({"a": [1, 1, 2]})
    new = pa.table({"a": [1, 3, 3]})
    assert pairs(snapshot_diff(old, new)) == [((1,), -1), ((3,), 2), ((2,), -1)]


@pytest.mark.parametrize("more", [[], [3.0, 3.0, 1.0], [math.nan, None, -0.0]])
@pytest.mark.parametrize("held", [[], [1.0, 1.0, None], [math.nan, 0.0]])
def test_the_change_of_a_table_that_only_grew(held, more):
    """The rows after the old ones, each with its copies: what the whole
    difference gives, for which the same rows are put in another order."""
    old = pa.table({"a": pa.array(held, pa.float64()), "b": pa.array(range(len(held)), pa.int64())})
    rest = pa.table({"a": pa.array(more, pa.float64()), "b": pa.array([7] * len(more), pa.int64())})
    new = pa.concat_tables([old, rest.cast(old.schema)])
    turned = new.take(pa.array(range(new.num_rows)[::-1], pa.int64()))
    got, want = (sorted(map(repr, pairs(snapshot_diff(old, t)))) for t in (new, turned))
    assert got == want
    assert sum(w for _, w in pairs(snapshot_diff(old, new))) == len(more)


U = 2.0**-52


@pytest.mark.parametrize(
    ("stored", "given", "largest", "same"),
    [
        (0.1, 0.1 * (1 + U), 0.0, True),
        (0.1, 0.1 * (1 + 2.0**-31), 0.0, True),
        (0.1, 0.1 * (1 + 2.0**-29), 0.0, False),
        (1e-17, -3e-17, 0.0, False),  # a mean near zero, by cancellation
        (1e-17, -3e-17, 1.0, True),
        (1e-3, 2e-3, 1.0, False),
        (0.0, -0.0, 0.0, True),
        (math.nan, math.nan, 0.0, True),
        (math.nan, 1.0, 1.0, False),
        (math.inf, 1.0, 1.0, False),
        (math.inf, -math.inf, 1.0, False),
        (None, 0.0, 1.0, False),
        (1.7e308, -1.7e308, 1.0, False),
    ],
)
@pytest.mark.parametrize("key", ["x", None], ids=str)
def test_what_rounding_explains(stored, given, largest, same, key):
    rows = pa.table(
        {
            "k": pa.array([key, key, "y"], pa.string()),
            "hi": pa.array([math.nan, math.nan, 0.5], pa.float64()),
            "m": pa.array([stored, given, 7.0], pa.float64()),
            WEIGHT: pa.array([-1, 1, 1], pa.int64()),
        }
    )
    left = beyond_rounding(rows, ["m"], largest)
    assert left.num_rows == (1 if same else 3)
    assert left.column("k").to_pylist()[-1] == "y"
    if not same:
        assert one_pair(left, ["m"]) is None  # the row of `y` has no partner
        assert repr(one_pair(left.slice(0, 2), ["m"])) == repr(("m", stored, given))


def test_what_is_exact_or_not_alone_is_not_rounding():
    """A `max` in another last digit, two rows under one key, another count, and
    a list, which has no code to pair rows by."""
    near = 0.1 * (1 + U)
    rows = pa.table(
        {
            "k": [1, 1, 2, 2, 2, 3, 3],
            "hi": [0.1, near, 0.5, 0.5, 0.5, 0.5, 0.5],
            "m": [0.1, 0.1, 0.1, near, 0.1, 0.1, near],
            WEIGHT: pa.array([-1, 1, -1, 1, 1, -1, 2], pa.int64()),
        }
    )
    assert beyond_rounding(rows, ["m"], 1.0).num_rows == 7
    assert one_pair(rows, ["m"]) is None
    assert beyond_rounding(rows, [], 1.0).num_rows == 7
    lists = rows.slice(0, 2).append_column("l", pa.array([[1], [1]])).select(["l", "m", WEIGHT])
    assert beyond_rounding(lists, ["m"], 1.0).num_rows == 2


def test_apply_change_checks_deletes_first():
    s = pa.schema([("a", pa.int64())])
    current = pa.table({"a": [1, 1, 2]}, schema=s)
    change = z([(3,), (1,)], [1, -1], s)
    assert sorted(arrow_rows(_apply_change(current, change, "t"))) == [(1,), (2,), (3,)]
    # Inserting and deleting a row that is not there is still an error.
    with pytest.raises(ValueError, match=r"cannot delete \(4,\) from t"):
        _apply_change(current, z([(4,), (4,)], [1, -1], s), "t")


def test_apply_change_deletes_one_copy_with_nulls_and_nans():
    s = pa.schema([("a", pa.int64()), ("x", pa.float64())])
    nan = float("nan")
    current = pa.Table.from_pylist(
        [{"a": a, "x": x} for a, x in [(1, 0.5), (1, 0.5), (None, nan), (2, None), (3, 1.0)]],
        schema=s,
    )
    change = z([(1, 0.5), (None, nan), (2, None), (4, 2.0)], [-1, -1, -1, 1], s)
    got = sorted(arrow_rows(_apply_change(current, change, "t")), key=repr)
    assert got == sorted([(1, 0.5), (3, 1.0), (4, 2.0)], key=repr)
    # Twice as many deletes as copies.
    with pytest.raises(ValueError, match=r"cannot delete \(1, 0.5\) from t"):
        _apply_change(current, z([(1, 0.5)], [-3], s), "t")


def test_negated():
    s = pa.schema([("a", pa.int64())])
    assert pairs(negated(z([(1,)], [2], s))) == [((1,), -2)]


def test_duplicate_keys_count_nulls_as_equal():
    t = pa.table({"k": [1, 1, 1, None, None, 2], "v": [0, 1, 2, 3, 4, 5]})
    assert duplicate_keys(t, ["k"]) == 3
    assert duplicate_keys(t, ["k"], pa.table({"k": [None, 2]})) == 1
    assert duplicate_keys(t, ["k", "v"]) == 0
