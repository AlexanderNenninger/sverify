"""Spark runs lists (#94): `unnest`, a list literal, an element, the length and an unordered
`collect()`, with the rows the reference gives, and an ordered `collect()` in the reference's
order (#2540)."""

from __future__ import annotations

import datetime
import json
from typing import Any

import ibis
import pytest

from sverify._lean_eval import inline_tables, lean_values
from sverify.engine import written_plan
from sverify.ibis_substrait import to_substrait
from sverify.sql.core._base import to_sql
from sverify_duckdb.sql import lift_duckdb
from sverify_spark.dialect import SPARK
from sverify_spark.engine import session

L = ibis.table({"k": "int64", "xs": "array<int64>"}, name="l")
T = ibis.table({"id": "int64", "name": "string", "qty": "int64"}, name="t")
L_ROWS = [(1, [1, 2, 3]), (2, []), (3, None), (4, [5, None]), (5, [7])]
T_ROWS = [(0, "a", 1), (1, "a", 2), (2, "b", None), (3, "b", 4), (4, None, 5)]

CASES: dict[str, Any] = {
    "unnest": (L.unnest("xs"), {"l": L_ROWS}),
    "list literal": (T.select("id", xs=ibis.literal([1, 2], "array<int64>")), {"t": T_ROWS}),
    "element and length": (L.select(L.k, a=L.xs[0], b=L.xs[-1], n=L.xs.length()), {"l": L_ROWS}),
    "collect": (T.group_by("name").aggregate(xs=T.qty.collect()), {"t": T_ROWS}),
    "collect then unnest": (
        T.group_by("name").aggregate(xs=T.qty.collect()).unnest("xs"),
        {"t": T_ROWS},
    ),
}


def bag(rows: list[tuple]) -> list[tuple]:
    """Rows as a multiset; the elements of a collected list in no order."""

    def f(v: Any) -> str:
        return repr(tuple(sorted(map(repr, v)))) if isinstance(v, (list, tuple)) else repr(v)

    return sorted(tuple(f(v) for v in r) for r in rows)


@pytest.mark.parametrize("label", CASES)
def test_spark_gives_the_references_rows(label: str) -> None:
    expr, tables = CASES[label]
    s = session()
    s.createDataFrame(L_ROWS, "k BIGINT, xs ARRAY<BIGINT>").createOrReplaceTempView("l")
    s.createDataFrame(T_ROWS, "id BIGINT, name STRING, qty BIGINT").createOrReplaceTempView("t")
    plan = written_plan(json.dumps(to_substrait(expr)))
    got = [tuple(r) for r in s.sql(to_sql(plan, SPARK)).collect()]
    want = lean_values(json.dumps(inline_tables(json.loads(plan), tables)))
    assert bag(got) == bag(want), label


@pytest.mark.parametrize(
    ("dtype", "literal", "value"),
    [
        ("DOUBLE", "1.5::DOUBLE", 1.5),
        ("DATE", "DATE '2024-01-02'", datetime.date(2024, 1, 2)),
        ("TIMESTAMP", "TIMESTAMP '2024-01-02 03:00:00'", datetime.datetime(2024, 1, 2, 3)),
    ],
)
def test_a_list_of_nulls_has_the_type_of_what_it_stands_beside(
    dtype: str, literal: str, value: Any
) -> None:
    """#6391: a nested literal took its first list's type, a `BIGINT`'s for NULLs. Spark casts
    no list of `BIGINT`s to one of dates, so the NULLs are written with the right type."""
    null = f"[CAST(NULL AS {dtype})]"
    sql = (
        f"SELECT id, [{null}, [{literal}]] AS n, CASE WHEN id > 1 THEN {null} ELSE [{literal}]"
        f" END AS c, coalesce(CASE WHEN id > 1 THEN {null} END, [{literal}]) AS d FROM t"
    )
    s = session()
    s.createDataFrame([(1,), (2,)], "id BIGINT").createOrReplaceTempView("t")
    plan = written_plan(json.dumps(lift_duckdb(sql, {"t": ibis.schema({"id": "int64"})}).plan))
    got = sorted(tuple(r) for r in s.sql(to_sql(plan, SPARK)).collect())
    both = [[None], [value]]
    assert got == [(1, both, [value], [value]), (2, both, [None], [None])]


def test_an_ordered_collect_keeps_the_references_order() -> None:
    expr = T.group_by("name").aggregate(xs=T.qty.collect(order_by=T.id.desc()))
    s = session()
    s.createDataFrame(T_ROWS, "id BIGINT, name STRING, qty BIGINT").createOrReplaceTempView("t")
    plan = written_plan(json.dumps(to_substrait(expr)))
    got = [tuple(r) for r in s.sql(to_sql(plan, SPARK)).collect()]
    want = lean_values(json.dumps(inline_tables(json.loads(plan), {"t": T_ROWS})))
    assert sorted(got, key=repr) == sorted(want, key=repr)
    assert ("a", [2, 1]) in got
