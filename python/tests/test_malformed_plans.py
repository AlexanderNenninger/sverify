"""Hand-edited Substrait plans the parser accepted and then misread (#4441): a
measure sorted by a column the input lacks (W34), a virtual-table decimal past
its precision (W37), a filter whose condition is not a boolean (W40), a LAG
whose default is not of its column's type or with a surplus argument (W45),
a value function with IGNORE NULLS, which the model ignored (W31), a constant
`arrow_cast` (W36) and a black box over a constant of another type (W39). Each is
now refused, and the well-formed plan it was edited from still runs. An `IN` over
decimals of two scales, which matched nothing, compares them (W15)."""

import base64
import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import ibis
import pytest

from sverify._checker import run_checker
from sverify._lean_eval import inline_tables, lean_values
from sverify.ibis_substrait import to_substrait

T = ibis.table({"k": "int64", "a": "int64", "b": "int64"}, name="t")
ROWS = [(1, 10, 2), (1, 20, 1), (2, 30, 3)]


def plan(expr: ibis.Table, rows: list[tuple] = ROWS) -> dict:
    p = json.loads(json.dumps(to_substrait(expr)))
    return inline_tables(p, {"t": rows})


def nodes(obj: Any, key: str) -> list[dict]:
    """Every object under `obj` that has `key`."""
    found: list[dict] = []
    stack = [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            if key in o:
                found.append(o)
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)
    return found


def refusal(p: dict) -> str:
    """The checker's message refusing `p`."""
    code, out, err = run_checker((), json.dumps(p))
    assert code != 0, out
    return out + err


def edited(expr: ibis.Table, key: str, edit: Callable[[dict], None]) -> dict:
    """`expr`'s plan, which runs as it is, with `edit` applied to its node
    holding `key`."""
    p = plan(expr)
    lean_values(json.dumps(p))
    (node,) = nodes(p, key)
    edit(node)
    return p


def field(i: int) -> dict:
    return {"selection": {"directReference": {"structField": {"field": i}}, "rootReference": {}}}


def test_a_measure_sorted_by_a_missing_column_is_refused() -> None:
    """W34: `FIRST(a ORDER BY $7)` over three columns was read with a sort on
    nothing, and gave another row's value."""

    def sort_by_7(n: dict) -> None:
        n["measures"][0]["measure"]["sorts"][0]["expr"] = field(7)

    p = edited(T.group_by("k").agg(f=T.a.first(order_by=T.b)), "measures", sort_by_7)
    assert "column 7 of the sort keys is out of range" in refusal(p)


@pytest.mark.parametrize(("unscaled", "scale"), [(12345, 0), (123456, 1)], ids=["12345", "12345.6"])
def test_a_virtual_table_decimal_past_its_precision_is_refused(unscaled: int, scale: int) -> None:
    """W37: 12345 in a DECIMAL(3, 0) cell was kept as it was, where the same
    literal in a projection overflows; so is 12345.6, at a scale of its own."""
    td = ibis.table({"d": "decimal(3,0)"}, name="t")
    p = plan(td.select(td.d), [(Decimal(123),)])
    lean_values(json.dumps(p))
    (cell,) = [n["literal"] for n in nodes(p, "literal") if "decimal" in n["literal"]]
    cell["decimal"]["value"] = base64.b64encode(unscaled.to_bytes(16, "little")).decode()
    cell["decimal"]["scale"] = scale
    assert "VALUES column 0 cannot hold" in refusal(p)


@pytest.mark.parametrize(
    "cond", [field(1), {"literal": {"i64": "1"}}, {"literal": {"string": "x"}}]
)
def test_a_filter_on_a_value_that_is_not_a_boolean_is_refused(cond: dict) -> None:
    """W40: a filter on an integer column, the literal 1 or a string kept no
    row, where an engine reads `WHERE 1` its own way."""

    def condition(n: dict) -> None:
        n["condition"] = cond

    p = edited(T.filter(T.a > 0), "condition", condition)
    assert "a filter condition must be a boolean" in refusal(p)


@pytest.mark.parametrize(
    "edit",
    [
        lambda args: args.__setitem__(2, {"value": {"literal": {"string": "x"}}}),
        lambda args: args.__setitem__(2, {"value": {"literal": {"fp64": 2.5}}}),
        lambda args: args.append({"value": {"literal": {"i64": "0"}}}),
    ],
    ids=["string default", "double default", "fourth argument"],
)
def test_a_lag_with_a_default_of_another_type_or_a_surplus_argument_is_refused(
    edit: Callable[[list], None],
) -> None:
    """W45: an integer column's LAG took a string or a double default, which
    mixed kinds in one column, and a fourth argument was dropped."""
    p = edited(
        T.select(x=T.a.lag(1, 99).over(order_by=T.b)),
        "windowFunction",
        lambda n: edit(n["windowFunction"]["arguments"]),
    )
    assert "lag" in refusal(p)


@pytest.mark.parametrize(
    "expr", [T.a.lag(1).over(order_by=T.b), T.a.lead(1).over(order_by=T.b)], ids=["lag", "lead"]
)
def test_a_value_function_ignoring_nulls_is_refused(expr: ibis.Value) -> None:
    """W31: `null_handling: IGNORE_NULLS` on LAG or LEAD was read as keeping
    NULLs."""

    def ignore_nulls(n: dict) -> None:
        n["windowFunction"]["options"] = [{"name": "null_handling", "preference": ["IGNORE_NULLS"]}]

    p = edited(T.select(x=expr), "windowFunction", ignore_nulls)
    assert "with IGNORE NULLS is not supported" in refusal(p)


def decimal(unscaled: int, precision: int, scale: int) -> dict:
    value = base64.b64encode(unscaled.to_bytes(16, "little", signed=True)).decode()
    return {"literal": {"decimal": {"value": value, "precision": precision, "scale": scale}}}


def in_option(option: dict) -> dict:
    """`d IN (option)` over the DECIMAL(5, 2) values 1.50 and 1.60."""
    td = ibis.table({"d": "decimal(5,2)"}, name="t")
    p = plan(td.select(x=td.d.isin([Decimal("1.50")])), [(Decimal("1.50"),), (Decimal("1.60"),)])
    (node,) = nodes(p, "singularOrList")
    node["singularOrList"]["options"] = [option]
    return p


@pytest.mark.parametrize(
    "option", [decimal(150, 5, 2), decimal(15, 2, 1), decimal(1500, 4, 3)], ids=["2", "1", "3"]
)
def test_in_compares_decimals_of_two_scales(option: dict) -> None:
    """W15: `d IN (1.5)` with 1.5 at another scale than `d` was NULL."""
    assert lean_values(json.dumps(in_option(option))) == [(True,), (False,)]


def test_in_of_a_decimal_and_a_double_is_refused() -> None:
    """W15: as `d = 1.5e0` is."""
    assert "a non-number is not supported" in refusal(in_option({"literal": {"fp64": 1.5}}))


def call_of(name: str, *args: dict) -> dict:
    """`name(args)` in place of the plan's one call, `a + 1`."""
    p = plan(T.select(x=T.a + 1))
    (ext,) = p["extensions"]
    ext["extensionFunction"]["name"] = name
    (node,) = nodes(p, "scalarFunction")
    node["scalarFunction"]["arguments"] = [{"value": {"literal": a}} for a in args]
    return p


def test_a_constant_arrow_cast_is_refused() -> None:
    """W36: `arrow_cast(1000, 'Int8')` gave 1000, which no Int8 holds."""
    p = call_of("arrow_cast", {"i64": "1000"}, {"string": "Int8"})
    assert "unsupported function arrow_cast" in refusal(p)


def test_a_black_box_checks_a_constant_list() -> None:
    """W39: `list_sum([1.5, 2.5])`, a function of integers here, was NULL, though
    the same list in a column was refused. Every element counts, not the first."""
    one, two, half = {"i64": "1"}, {"i64": "2"}, {"fp64": 2.5}
    null = {"null": {"i64": {"nullability": "NULLABILITY_NULLABLE"}}}
    got = lean_values(json.dumps(call_of("list_sum", {"list": {"values": [null, one, two]}})))
    assert got == [(3,)] * len(ROWS)
    for values in ([half, half], [null, half], [one, half]):
        p = call_of("list_sum", {"list": {"values": values}})
        assert "list_sum of a value of kind" in refusal(p)
