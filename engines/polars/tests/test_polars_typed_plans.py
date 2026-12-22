"""Plans whose types Polars read wrongly (#4359, #4492): decimal operands and
declared results, a virtual table's declared types and TIME unit, nested integers
to widen, a list of lists, a decimal column to widen, and a negative REPEAT count.
Most plans are written by hand, as Lean writes them."""

import datetime as dt
import json
from decimal import Decimal
from typing import Any

import ibis
import pyarrow as pa
import pytest

from sverify.ibis_substrait import to_substrait_json
from sverify_polars.engine import run
from sverify_polars.expr import Unsupported

N = {"nullability": "NULLABILITY_NULLABLE"}


def sel(i: int) -> dict:
    return {"selection": {"directReference": {"structField": {"field": i}}, "rootReference": {}}}


def dec(p: int, s: int) -> dict:
    return {"decimal": {"precision": p, "scale": s, **N}}


def call(ref: int, args: list, out: Any = None, opts: Any = None) -> dict:
    f: dict = {"functionReference": ref, "arguments": [{"value": a} for a in args]}
    if out:
        f["outputType"] = out
    if opts:
        f["options"] = opts
    return {"scalarFunction": f}


def plan(read: dict, exprs: list, names: list, fns: tuple = ()) -> str:
    n = len(read["baseSchema"]["names"])
    project = {
        "common": {"emit": {"outputMapping": list(range(n, n + len(exprs)))}},
        "input": {"read": read},
        "expressions": exprs,
    }
    ext = [{"extensionFunction": {"functionAnchor": k + 1, "name": f}} for k, f in enumerate(fns)]
    root = {"root": {"input": {"project": project}, "names": names}}
    return json.dumps({"extensions": ext, "relations": [root]})


def named(names: list, types: list) -> dict:
    schema = {"names": names, "struct": {"types": types, "nullability": "NULLABILITY_REQUIRED"}}
    return {"baseSchema": schema, "namedTable": {"names": ["t"]}}


def virtual(names: list, types: list, rows: list) -> dict:
    schema = {"names": names, "struct": {"types": types, "nullability": "NULLABILITY_REQUIRED"}}
    fields = [{"fields": [{"literal": cell} for cell in row]} for row in rows]
    return {"baseSchema": schema, "virtualTable": {"expressions": fields}}


def decimals(**cols: tuple[list, int, int]) -> dict:
    t = {
        k: pa.array([Decimal(v) for v in vs], pa.decimal128(p, s)) for k, (vs, p, s) in cols.items()
    }
    return {"t": pa.table(t)}


def test_floor_modulus_of_decimals_fits_the_declared_type() -> None:
    """U16: `-0.01 % 99999.99` with FLOOR is 99999.98, which the declared
    DECIMAL(10, 2) holds; the dividend's DECIMAL(3, 2) is not the bound."""
    floor = [{"name": "division_type", "preference": ["FLOOR"]}]
    p = plan(named(["a", "b"], [dec(3, 2), dec(10, 2)]),
             [call(1, [sel(0), sel(1)], dec(10, 2), floor)], ["r"], ("modulus",))  # fmt: skip
    got = run(p, decimals(a=(["-0.01"], 3, 2), b=(["99999.99"], 10, 2)))
    assert got.column(0).to_pylist() == [Decimal("99999.98")]


def test_a_zero_decimal_divisor_gives_null_not_an_overflow() -> None:
    """U17: a dividend whose quotient would not fit, by 0, is NULL, as a
    small one is."""
    p = plan(named(["a", "b"], [dec(10, 0), {"i64": N}]),
             [call(1, [sel(0), sel(1)], dec(10, 4))], ["r"], ("sverify_decimal_div",))  # fmt: skip
    t = {"a": pa.array([Decimal(10**7), Decimal(1)], pa.decimal128(10, 0)), "b": pa.array([0, 0])}
    assert run(p, {"t": pa.table(t)}).column(0).to_pylist() == [None, None]


def test_an_integer_literal_counts_its_own_digits() -> None:
    """U18: `DECIMAL(38, 20) % 7` types 7 as DECIMAL(1, 0) (D79), so it fits 38
    digits and runs."""
    p = plan(named(["d"], [dec(38, 20)]),
             [call(1, [sel(0), {"literal": {"i64": "7"}}])], ["r"], ("modulus",))  # fmt: skip
    got = run(p, decimals(d=(["10.5"], 38, 20)))
    assert got.column(0).to_pylist() == [Decimal("3.5")]


def test_a_scale_zero_decimal_divisor() -> None:
    """U19: a DECIMAL(5, 0) divisor divides as an integer one does."""
    p = plan(named(["a", "b"], [dec(10, 2), dec(5, 0)]),
             [call(1, [sel(0), sel(1)], dec(20, 6))], ["r"], ("sverify_decimal_div",))  # fmt: skip
    got = run(p, decimals(a=(["1.00"], 10, 2), b=(["3"], 5, 0)))
    assert got.column(0).to_pylist() == [Decimal("0.333333")]


def test_a_negative_repeat_count_repeats_to_empty() -> None:
    """U22: a count below -2^62 does not wrap past the size check."""
    count = {"literal": {"i64": str(-(2**62) - 1)}}
    p = plan(named(["s"], [{"string": N}]), [call(1, [sel(0), count])], ["r"], ("repeat",))
    assert run(p, {"t": pa.table({"s": ["ab"]})}).column(0).to_pylist() == [""]


@pytest.mark.parametrize("rows", [[], [[{"null": {"string": N}}]]], ids=["empty", "null"])
def test_a_virtual_column_without_values_keeps_its_declared_type(rows: list) -> None:
    """U30: an empty or all-NULL string column stays a string."""
    got = run(plan(virtual(["s"], [{"string": N}], rows), [sel(0)], ["s"]), {})
    assert pa.types.is_large_string(got.schema.field(0).type) or pa.types.is_string(
        got.schema.field(0).type
    )


@pytest.mark.parametrize(
    "ty, cell",
    [({"time": N}, {"time": "3600000000"}),
     ({"precisionTime": {"precision": 6, **N}},
      {"precisionTime": {"precision": 6, "value": "3600000000"}})],
    ids=["time", "precisionTime"],
)  # fmt: skip
def test_a_virtual_time_counts_microseconds(ty: dict, cell: dict) -> None:
    """U32: 3,600,000,000 µs is 01:00:00."""
    got = run(plan(virtual(["t"], [ty], [[cell]]), [sel(0)], ["t"]), {})
    assert got.column(0).to_pylist() == [dt.time(1, 0)]


def test_a_list_of_narrow_integers_widens() -> None:
    """U36: a list<int32> column reads as the plan's list<i64>."""
    p = plan(named(["l"], [{"list": {"type": {"i64": N}, **N}}]), [sel(0)], ["l"])
    got = run(p, {"t": pa.table({"l": pa.array([[1, 2]], pa.list_(pa.int32()))})})
    assert got.column(0).to_pylist() == [[1, 2]]


def test_a_list_of_lists_stays_nested() -> None:
    """#4492, Y25: `[a, b]` of two lists holds two lists, a NULL and an empty one
    included; `pl.concat_list` joined their items, and `length` counted those."""
    t = ibis.table({"a": "array<int64>", "b": "array<int64>"}, name="t")
    ints = pa.list_(pa.int64())
    rows = {"a": pa.array([[1, 2], None, []], ints), "b": pa.array([[3], [4], [None]], ints)}
    pair = ibis.array([t.a, t.b])
    expr = t.select(n=pair.length(), first=pair[0], pair=pair, one=ibis.array([t.a]))
    assert run(to_substrait_json(expr), {"t": pa.table(rows)}).to_pylist() == [
        {"n": 2, "first": [1, 2], "pair": [[1, 2], [3]], "one": [[1, 2]]},
        {"n": 2, "first": None, "pair": [None, [4]], "one": [None]},
        {"n": 2, "first": [], "pair": [[], [None]], "one": [[]]},
    ]


def test_a_decimal_column_widens_at_its_scale() -> None:
    """#4492, Y27: a file's `DECIMAL(8, 2)` is read as the plan's `DECIMAL(10, 2)`,
    also in a list, as `Scan.widens` accepts it; another scale or a greater
    precision is refused."""
    t = ibis.table({"d": "decimal(10, 2)", "l": "array<decimal(10, 2)>"}, name="t")
    plan_ = to_substrait_json(t.select(d=t.d, l=t.l))

    def read(p: int, s: int) -> pa.Table:
        ty = pa.decimal128(p, s)
        v = Decimal(15).scaleb(-1)
        cols = {"d": pa.array([v, None], ty), "l": pa.array([[v], [None]], pa.list_(ty))}
        return run(plan_, {"t": pa.table(cols)})

    got = read(8, 2)
    assert got.schema.field("d").type == pa.decimal128(10, 2)
    assert got.to_pylist() == [
        {"d": Decimal("1.50"), "l": [Decimal("1.50")]},
        {"d": None, "l": [None]},
    ]
    for p, s in ((12, 2), (8, 1)):
        with pytest.raises(Unsupported, match="the plan expects"):
            read(p, s)
