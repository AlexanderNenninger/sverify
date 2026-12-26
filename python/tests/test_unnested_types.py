"""An unnested column has the type of its list's elements, so a query on it is the query on a
plain column of that type (#6110). The producer took the list's type for it: it refused
comparisons with a constant, and computed products of decimals as doubles."""

import json
from collections.abc import Callable
from decimal import Decimal as D
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify.ibis_substrait import to_substrait_json

ELEMENTS = ("float64", "float32", "decimal(9,2)", "int64")

QUERIES: dict[str, Callable[[Any], Any]] = {
    "less than a constant": lambda t: t.filter(t.a < 3),
    "equal to 0.1": lambda t: t.filter(t.a == 0.1),
    "less than a column": lambda t: t.filter(t.a < t.y),
    "in": lambda t: t.filter(t.a.isin([0.1, 3.3])),
    "renamed": lambda t: t.rename(b="a").filter(_.b < 3),
    "product": lambda t: t.select(r=t.a * t.a),
    "product after a filter": lambda t: t.filter(t.y > 0).select(r=t.a * t.a),
    "product of a constant": lambda t: t.select(r=t.a * 0.1),
    "sum of two": lambda t: t.select(r=t.a + t.y),
    "quotient": lambda t: t.select(r=t.a * t.a / 3),
    "sum": lambda t: t.a.sum().as_table(),
    "fill_null": lambda t: t.select(r=t.a.fill_null(0.1)),
    "greatest": lambda t: t.select(r=ibis.greatest(t.a, t.y)),
    "union": lambda t: t.select("a").union(t.select(a="y")),
    "first": lambda t: t.group_by("y").agg(r=t.a.first(order_by=t.a)),
}


def written(t: Any, query: Callable[[Any], Any]) -> str:
    """The plan of `query` on `t`, or the refusal."""
    try:
        return to_substrait_json(query(t))
    except sv.errors.UnsupportedError as e:
        return str(e)


@pytest.mark.parametrize("element", ELEMENTS)
@pytest.mark.parametrize("query", QUERIES.values(), ids=list(QUERIES))
def test_a_query_on_an_unnested_column_is_the_query_on_a_plain_one(
    query: Callable[[Any], Any], element: str
) -> None:
    lists = ibis.table({"a": f"array<{element}>", "y": element}, name="t").unnest("a")
    plain = ibis.table({"a": element, "y": element}, name="t")
    unnested, stored = read(to_substrait_json(lists)), read(to_substrait_json(plain))
    assert written(lists, query).replace(unnested, stored) == written(plain, query)


def read(plan: str) -> str:
    """The text of the relation under `plan`'s root."""
    return json.dumps(json.loads(plan)["relations"][0]["root"]["input"])


@pytest.mark.parametrize("engine", PROFILED)
def test_unnested_decimals_are_multiplied_exactly(engine: str) -> None:
    values = [D("1234567.89"), D("0.10"), D("-0.05")]
    table = pa.table({"a": pa.array([values], pa.list_(pa.decimal128(9, 2)))})
    con = sv.connect()
    con.put("t", table)
    u = ibis.table({"a": "array<decimal(9,2)>"}, name="t").unnest("a")
    report = sv.verify(u.select(r=u.a * u.a), on_inferred="ignore")
    rows = report.run(con, engine).column("r").to_pylist()
    assert sorted(rows) == sorted(v * v for v in values)
