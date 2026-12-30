"""The size of what the Polars writer writes (#6713): each function nested in itself, which grew
with a power of the depth where a shim repeats its operand. Three clamps of a double took
gigabytes for one row. The size is measured, not the memory, so the test is cheap and exact."""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable
from typing import Any

import polars as pl
import pytest

from sverify._lean_tables import export
from sverify_polars.expr import US, Binds, Exprs, Unsupported, Val

DEPTH = 8

#: A type's dtype, its Substrait type and a literal of it.
NULLABLE = {"nullability": "NULLABILITY_NULLABLE"}
TYPES: dict[str, tuple[Any, dict, dict]] = {
    "f64": (pl.Float64, {"fp64": NULLABLE}, {"fp64": 3.0}),
    "i64": (pl.Int64, {"i64": NULLABLE}, {"i64": "3"}),
    "str": (pl.String, {"string": NULLABLE}, {"string": "a"}),
    "bool": (pl.Boolean, {"bool": NULLABLE}, {"boolean": True}),
    "date": (pl.Date, {"date": NULLABLE}, {"date": 3}),
    "ts": (US, {"precisionTimestamp": {"precision": 6, **NULLABLE}}, {}),
    "dec": (
        pl.Decimal(12, 2),
        {"decimal": {"precision": 12, "scale": 2, **NULLABLE}},
        {},
    ),
}
NAMES = sorted({r["name"] for r in export("functions")})
X = {"directReference": {"structField": {"field": 0}}}
COLUMN = {"selection": {**X, "rootReference": {}}}
ELEMENT = {"selection": {**X, "lambdaParameterReference": {"stepsOut": 0}}}


def call(name: str, *args: dict, **more: Any) -> dict:
    ref = NAMES.index(name)
    return {
        "scalarFunction": {
            "functionReference": ref,
            "arguments": [{"value": a} for a in args],
            **more,
        }
    }


def cast(to: str) -> Callable[[dict], dict]:
    return lambda x: {"cast": {"input": x, "type": TYPES[to][1]}}


def written(j: dict, dtype: Any, in_lambda: bool) -> tuple[Val, Binds]:
    functions, binds = dict(enumerate(NAMES)), []
    if in_lambda:
        return Exprs(functions, [], binds=binds).lambda_body(dtype, j), binds
    return Exprs(functions, [dtype], binds=binds)(j), binds


def size(j: dict, dtype: Any, in_lambda: bool) -> int:
    v, binds = written(j, dtype, in_lambda)
    exprs = [v.expr, *(i.flag for i in v.issues), *(e for _, e in binds)]
    return sum(len(e.meta.serialize(format="binary")) for e in exprs)


def shapes() -> dict[str, tuple[str, Callable[[dict], dict]]]:
    """Each function over its own result, beside a literal and with itself on both sides, and the
    forms the writer reads apart from its table."""
    out: dict[str, tuple[str, Callable[[dict], dict]]] = {}
    for n in NAMES:
        for t, (_, _, lit) in TYPES.items():
            c = {"literal": lit}
            out[f"{n}(x) {t}"] = t, lambda x, n=n: call(n, x)
            if lit:
                out[f"{n}(x, c) {t}"] = t, lambda x, n=n, c=c: call(n, x, c)
                out[f"{n}(c, x) {t}"] = t, lambda x, n=n, c=c: call(n, c, x)
    text = lambda s: {"literal": {"string": s}}  # noqa: E731
    number = lambda n: {"literal": {"i64": str(n)}}  # noqa: E731
    clamp = lambda x: call(  # noqa: E731
        "least", call("greatest", x, {"literal": {"fp64": -5.0}}), {"literal": {"fp64": 800.0}}
    )
    floor = {"options": [{"name": "division_type", "preference": ["FLOOR"]}]}
    out |= {
        "clamp": ("f64", clamp),
        "exp of a clamp": ("f64", lambda x: call("exp", clamp(x))),
        "clamp of dates": (
            "date",
            lambda x: call(
                "least",
                call("greatest", x, {"literal": {"date": 1}}),
                {"literal": {"date": 9}},
            ),
        ),
        "clamp of text": (
            "str",
            lambda x: call("least", call("greatest", x, text("b")), text("y")),
        ),
        "greatest of six texts": (
            "str",
            lambda x: call("greatest", x, call("greatest", *[text(c) for c in "ab"])),
        ),
        "round to digits": ("f64", lambda x: call("round", x, number(2))),
        "replace": ("str", lambda x: call("replace", x, text("a"), text("b"))),
        "regexp_replace": ("str", lambda x: call("regexp_replace", x, text("a"), text("b"))),
        "substring": ("str", lambda x: call("substring", x, number(2), number(3))),
        "date_trunc": ("ts", lambda x: call("date_trunc", text("month"), x)),
        "date_trunc of a date": ("date", lambda x: call("date_trunc", text("month"), x)),
        "integer // rounding down": (
            "i64",
            lambda x: call("divide", x, number(3), **floor),
        ),
        "double to integer and back": ("f64", lambda x: cast("f64")(cast("i64")(x))),
        "double to decimal and back": ("f64", lambda x: cast("f64")(cast("dec")(x))),
        "integer to decimal and back": ("i64", lambda x: cast("i64")(cast("dec")(x))),
    }
    return out


def _written_nested(t: str, f: Callable[[dict], dict]) -> bool:
    """Does the writer take the call over its own result?"""
    try:
        written(f(f(COLUMN)), TYPES[t][0], in_lambda=False)
    except (Unsupported, ValueError, KeyError, AssertionError):
        return False
    return True


SHAPES = {name: (t, f) for name, (t, f) in shapes().items() if _written_nested(t, f)}


@pytest.mark.parametrize("in_lambda", [False, True], ids=["column", "in a lambda"])
def test_no_function_multiplies_its_operand(in_lambda: bool) -> None:
    """One more copy at each of the five levels past the third would be 32 times the size. The sum
    of the levels is within 10 times: each adds its own, and a lambda's each check reads every bound
    value."""
    grown = {}
    for shape, (t, f) in SHAPES.items():
        x, found = ELEMENT if in_lambda else COLUMN, []
        for depth in range(1, DEPTH + 1):
            x = f(x)
            if depth in (3, DEPTH):
                found.append(size(x, TYPES[t][0], in_lambda))
        if found[1] > 10 * found[0]:
            grown[shape] = found
    assert not grown
    assert {"clamp", "divide(x, c) f64", "negate(x) i64"} <= set(SHAPES) and len(SHAPES) > 80


SPECIAL = [0.0, -0.0, math.nan, math.inf, -math.inf, None, 1.0, -5.0, 800.0, 5e-324, -801.5]
VALUES: dict[str, list] = {
    "f64": SPECIAL,
    "i64": [0, 1, -1, 7, None, 62],
    "str": ["", "a", "ba", None, "é"],
    "date": [dt.date(2024, 2, 29), None, dt.date(1969, 12, 31)],
}


@pytest.mark.parametrize("mode", ["streaming", "in-memory"])
@pytest.mark.parametrize("shape", [s for s in SHAPES if SHAPES[s][0] in VALUES])
def test_a_bound_operand_gives_the_copies_value(shape: str, mode: Any) -> None:
    """The same bits as without binds, twice nested, on columns and in a lambda."""
    t, f = SHAPES[shape]
    dtype = TYPES[t][0]
    functions = dict(enumerate(NAMES))
    copied = Exprs(functions, [dtype])(f(f(COLUMN)))
    frame = pl.DataFrame({"c0": pl.Series(VALUES[t], dtype=dtype)})

    def rows(v: Val, binds: Binds) -> pl.DataFrame:
        lf = frame.lazy()
        for name, e in binds:
            lf = lf.with_columns(e.alias(name))
        stops = pl.any_horizontal([pl.lit(False), *(i.flag for i in v.issues)])
        return lf.with_columns(q=v.expr, stops=stops).select("q", "stops").collect(engine=mode)

    try:
        want = rows(copied, [])
    except pl.exceptions.PolarsError:
        pytest.skip("the call fails on these values")
    bound = rows(*written(f(f(COLUMN)), dtype, in_lambda=False))
    assert bound.equals(want) and repr(bound.rows()) == repr(want.rows())
    body, _ = written(f(f(ELEMENT)), dtype, in_lambda=True)
    lists = pl.LazyFrame({"l": pl.Series([VALUES[t], [], None], dtype=pl.List(dtype))})
    got = lists.select(
        q=pl.col("l").list.eval(body.expr),
        stops=pl.any_horizontal(
            [pl.lit(False), *(pl.col("l").list.eval(i.flag).list.any() for i in body.issues)]
        ),
    ).collect(engine=mode)
    assert repr(got["q"].to_list()) == repr([want["q"].to_list(), [], None])
    assert got["stops"][0] == want["stops"].any()
