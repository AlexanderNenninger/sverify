"""A double's sort and partition keys are written with one zero (#6160)."""

from __future__ import annotations

import re

import ibis
import pytest
from ibis import _

from sverify.engines.plan import to_sql
from sverify.ibis_substrait import to_substrait_json
from sverify_snowflake.dialect import SNOWFLAKE

T = ibis.table({"id": "int64", "x": "float64", "s": "string", "v": "float64"}, name="t")
W = ibis.window

#: A double's key as Snowflake gets it, over some column.
KEY = r"\(CASE WHEN (\S+) = 0 THEN CAST\('0' AS FLOAT\) ELSE \1 END\)"


def _sql(expr: ibis.Table, distinct: bool = False) -> str:
    plan = to_substrait_json(expr)
    if distinct:  # Ibis has no SUM(DISTINCT)
        assert plan.count("INVOCATION_ALL") == 1
        plan = plan.replace("INVOCATION_ALL", "INVOCATION_DISTINCT")
    return to_sql(plan, SNOWFLAKE, rows="multiset")


@pytest.mark.parametrize(
    "expr",
    [
        T.order_by(["x", "id"]).limit(3),
        T.order_by([ibis.desc("x"), "id"]).limit(3),
        T.mutate(r=ibis.rank().over(W(order_by="x"))),
        T.mutate(r=ibis.row_number().over(W(group_by="s", order_by=["x", "id"]))),
        T.mutate(r=T.id.sum().over(W(order_by=["x", "id"], preceding=None, following=0))),
    ],
    ids=["sort", "sort-desc", "rank", "row-number", "running-sum"],
)
def test_a_sort_by_a_double_has_one_zero(expr: ibis.Table) -> None:
    sql = _sql(expr)
    keys = re.findall(r"ORDER BY (.*?NULLS (?:FIRST|LAST), .*?NULLS (?:FIRST|LAST))", sql)
    assert keys, sql
    # The rank that puts NaN last, then the value.
    assert all(re.search(rf"NULLS (?:FIRST|LAST), {KEY} (?:ASC|DESC)", k) for k in keys), keys


@pytest.mark.parametrize(
    ("expr", "distinct"),
    [
        (T.mutate(r=ibis.row_number().over(W(group_by="x", order_by="id"))), False),
        (T.mutate(r=T.id.sum().over(W(group_by="x"))), False),
        # The shift by the group's mean, one per group.
        (T.group_by("x").aggregate(r=T.v.var(how="pop")), False),
        # The first row of each value of a DISTINCT argument, per group.
        (T.group_by("x").aggregate(r=T.id.sum()), True),
    ],
    ids=["row-number", "sum", "variance", "sum-distinct"],
)
def test_a_partition_by_a_double_has_one_zero(expr: ibis.Table, distinct: bool) -> None:
    sql = _sql(expr, distinct)
    parts = re.findall(r"PARTITION BY (\S+(?: WHEN .*? END\))?)", sql)
    assert parts and all(re.match(KEY, p) for p in parts), sql


def test_other_keys_and_the_columns_stay_as_they_are() -> None:
    window = W(group_by=["id", "s"], order_by="s")
    assert "= 0 THEN" not in _sql(T.mutate(r=ibis.rank().over(window)).select("id", "r"))
    # Groups hold the two zeros as one on Snowflake.
    assert not re.search(KEY, _sql(T.group_by("x").aggregate(n=_.count())))
    # The key alone is rewritten: the double a query returns keeps its zero's sign.
    sql = _sql(T.order_by(["x", "id"]).limit(3).select("x"))
    assert not re.search(KEY + " AS ", sql), sql
