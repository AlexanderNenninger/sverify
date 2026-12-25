"""`check_keys` and `check_unique` (`sverify.partition`) group in Arrow. They
report what the loops they replaced did: the same verdict, and the same row
named in the message (#1447)."""

import datetime as dt
import math
import struct
from collections.abc import Mapping, Sequence

import pyarrow as pa
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sverify.partition import check_keys, check_unique


def _key_value(v):
    """A key as Lean's `keyOf` has it: a double canonical (`canonV`), then by its bits."""
    if isinstance(v, float):
        return ("f", struct.pack("<d", math.nan if v != v else v + 0.0))
    return v


def old_check_keys(shards, keys):
    owner: dict[tuple, int] = {}
    for i, shard in enumerate(shards):
        for t, names in keys.items():
            columns = [shard[t].column(n).to_pylist() for n in names]
            for key in zip(*columns, strict=True):
                k = tuple(map(_key_value, key))
                j = owner.setdefault(k, i)
                if j != i:
                    raise ValueError(
                        f"split key {key} (columns {list(names)} of {t}) is on shards {j} and {i}"
                    )


def old_check_unique(tables, unique):
    for t, sets in unique.items():
        for names in sets:
            seen: set[tuple] = set()
            for piece in tables[t]:
                columns = [piece.column(n).to_pylist() for n in names]
                for key in zip(*columns, strict=True):
                    k = tuple(map(_key_value, key))
                    if k in seen:
                        raise ValueError(f"{t} has two rows with {list(names)} = {key}")
                    seen.add(k)


def _outcome(f, *args) -> str | None:
    try:
        f(*args)
    except ValueError as e:
        return str(e)
    return None


_INTS = st.one_of(st.none(), st.integers(0, 3))
_FLOATS = st.one_of(st.none(), st.sampled_from([0.0, -0.0, 1.5, math.nan, math.inf]))
_STRS = st.one_of(st.none(), st.sampled_from(["a", "b", ""]))
_ROW = st.tuples(_INTS, _FLOATS, _STRS)


_INT64 = pa.int64()


def _table(rows: Sequence[tuple], ints: pa.DataType = _INT64) -> pa.Table:
    a, b, c = (list(col) for col in zip(*rows, strict=True)) if rows else ([], [], [])
    return pa.table(
        {
            "a": pa.array(a, ints),
            "b": pa.array(b, pa.float64()),
            "c": pa.array(c, pa.string()),
        }
    )


# The integer types the schema check takes for a column declared int64 (#5688).
_INT_TYPES = st.sampled_from([_INT64, pa.int32(), pa.uint32(), pa.uint8()])
_TABLE = st.builds(_table, st.lists(_ROW, max_size=6), _INT_TYPES)
_NAMES = st.sampled_from([["a"], ["b"], ["c"], ["a", "b"], ["b", "c"], ["a", "b", "c"]])


@settings(max_examples=300, deadline=None)
@given(
    shards=st.lists(st.fixed_dictionaries({"t": _TABLE, "u": _TABLE}), max_size=4),
    names=_NAMES,
    both=st.booleans(),
)
def test_check_keys_reports_what_the_loop_did(shards, names, both):
    keys: Mapping[str, Sequence[str]] = {"t": names, "u": names} if both else {"t": names}
    assert _outcome(check_keys, shards, keys) == _outcome(old_check_keys, shards, keys)


@settings(max_examples=300, deadline=None)
@given(
    pieces=st.lists(_TABLE, max_size=4),
    sets=st.lists(_NAMES, min_size=1, max_size=2),
)
def test_check_unique_reports_what_the_loop_did(pieces, sets):
    tables, unique = {"t": pieces}, {"t": sets}
    assert _outcome(check_unique, tables, unique) == _outcome(old_check_unique, tables, unique)


def test_a_key_split_over_two_shards_names_the_first_row():
    t = _table([(1, 0.0, "a"), (2, 0.0, "a")])
    u = _table([(2, 0.0, "a"), (1, -0.0, "a")])
    shards = [{"t": t}, {"t": u}]
    with pytest.raises(ValueError, match=r"split key \(2, 0.0\) .* is on shards 0 and 1"):
        check_keys(shards, {"t": ["a", "b"]})


def test_signed_zeros_and_nans_are_one_key_as_keyof_has_them():
    """Lean's `keyOf` maps a double through `canonV`: one zero and one NaN (D31, #1519)."""
    nan = float("nan")
    t = _table([(None, 0.0, "a"), (None, nan, "a")])
    u = _table([(None, -0.0, "a"), (None, nan, "a")])
    with pytest.raises(ValueError, match="is on shards 0 and 1"):
        check_keys([{"t": t}, {"t": u}], {"t": ["a", "b"]})
    for a, b in ((0.0, -0.0), (nan, -nan)):
        with pytest.raises(ValueError, match="is on shards 0 and 1"):
            shards = [{"t": _table([(None, a, "a")])}, {"t": _table([(None, b, "a")])}]
            check_keys(shards, {"t": ["b"]})


_INSTANT = dt.datetime(2020, 1, 1, tzinfo=dt.UTC)


@pytest.mark.parametrize(
    ("value", "one", "other"),
    [
        (7, pa.uint32(), pa.int64()),
        (7, pa.uint8(), pa.int32()),
        (_INSTANT, pa.timestamp("us", "UTC"), pa.timestamp("us", "+00:00")),
    ],
)
def test_equal_keys_of_two_physical_types_are_one_key(value, one, other):
    """The schema check takes both types for one declared column, and the engine
    joins them as equal, so a split between them would lose the match (#5688)."""
    t, u = (pa.table({"k": pa.array([value], ty)}) for ty in (one, other))
    with pytest.raises(ValueError, match="is on shards 0 and 1"):
        check_keys([{"t": t}, {"t": u}], {"t": ["k"]})
    with pytest.raises(ValueError, match="t has two rows with"):
        check_unique({"t": [t, u]}, {"t": [["k"]]})


def test_a_join_key_split_over_integer_types_is_refused_through_run_sharded():
    """The run of #5688: it returned no row where the join has one."""
    import ibis

    from sverify.engine import connect, substrait_json
    from sverify.partition import run_sharded

    con = connect()
    con.create("orders", ibis.schema({"id": "int64"}))
    con.create("customers", ibis.schema({"id": "int64"}))
    plan = substrait_json(con, "SELECT o.id FROM orders o JOIN customers c ON o.id = c.id")

    def ids(values, ty):
        return pa.table({"id": pa.array(values, ty)})

    shards = [
        {"orders": ids([7], pa.uint32()), "customers": ids([], pa.int64())},
        {"orders": ids([], pa.uint32()), "customers": ids([7], pa.int64())},
    ]
    with pytest.raises(ValueError, match="is on shards 0 and 1"):
        run_sharded(plan, shards, keys={"orders": ["id"], "customers": ["id"]})


def test_a_repeated_key_across_pieces_is_named():
    pieces = [_table([(1, 0.0, "a")]), _table([(2, 0.0, "a"), (1, 0.0, "b")])]
    with pytest.raises(ValueError, match=r"t has two rows with \['a'\] = \(1,\)"):
        check_unique({"t": pieces}, {"t": [["a"]]})


def test_a_zero_key_split_over_shards_is_refused_through_run_sharded():
    """The grouped count of the issue's first row: `-0.0` and `0.0` are one group,
    so a split that puts them on two shards raises instead of counting twice."""
    import ibis

    from sverify.engine import connect, substrait_json
    from sverify.partition import run_sharded

    schema = ibis.schema({"k": "float64", "n": "int64"})
    con = connect()
    con.create("t", schema)
    plan = substrait_json(con, "SELECT k, COUNT(*) AS c FROM t GROUP BY k", semantics="duckdb")

    def shard(k):
        return {"t": pa.table({"k": pa.array([k], pa.float64()), "n": pa.array([1], pa.int64())})}

    with pytest.raises(ValueError, match="is on shards 0 and 1"):
        run_sharded(plan, [shard(0.0), shard(-0.0)], keys={"t": ["k"]})


@pytest.mark.parametrize(
    "a, b",
    [
        (pa.array(["x"], pa.string()), pa.array(["x"], pa.large_string())),
        (pa.array(["x"], pa.string_view()), pa.array(["x"], pa.string())),
        (pa.array([b"x"], pa.binary()), pa.array([b"x"], pa.large_binary())),
        (pa.array([1], pa.decimal128(5, 2)), pa.array([1], pa.decimal128(12, 2))),
    ],
    ids=["large_string", "string_view", "large_binary", "decimal"],
)
def test_one_key_in_types_a_schema_accepts_alike_is_one_key(a, b):
    """#4309: `widens` accepts each pair for one column, so the engine reads
    both shards' values as equal, and the check has to see them so too."""
    with pytest.raises(ValueError, match="is on shards 0 and 1"):
        check_keys([{"t": pa.table({"k": a})}, {"t": pa.table({"k": b})}], {"t": ["k"]})
    with pytest.raises(ValueError, match="two rows"):
        check_unique({"t": [pa.table({"k": a}), pa.table({"k": b})]}, {"t": [["k"]]})
