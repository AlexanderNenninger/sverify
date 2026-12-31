"""`substrait-check --delta` names the operators that block a delta plan
(#1484): each with the tables under it, where the plan has several."""

import json

import ibis
import pytest

from sverify.engine import NotIncrementalError, connect, delta_plans, plan_json

ORDERS = ibis.table({"id": "int64", "cust": "int64", "amount": "int64"}, name="o")
CUSTOMERS = ibis.table({"cid": "int64", "name": "string"}, name="c")
PREFIX = "not incrementally maintainable: no delta rule for "


def refusal(expr) -> str:
    with pytest.raises(NotIncrementalError) as e:
        delta_plans(plan_json(connect(), expr))
    return str(e.value)


def test_a_global_aggregate_is_named():
    assert refusal(ORDERS.aggregate(total=ORDERS.amount.sum())) == PREFIX + "aggregate over o"


def test_a_distinct_count_is_named():
    got = refusal(ORDERS.aggregate(n=ORDERS.cust.nunique()))
    assert got.startswith(PREFIX + "aggregate over o")
    assert "left join" not in got and "window" not in got


def test_a_left_join_names_its_tables():
    left = ORDERS.left_join(CUSTOMERS, ORDERS.cust == CUSTOMERS.cid).select(ORDERS.id)
    assert refusal(left) == PREFIX + "left join over o, c"


def test_a_window_is_named():
    running = ORDERS.select(total=ORDERS.amount.sum().over(group_by="cust", order_by="id"))
    assert refusal(running) == PREFIX + "window over o"


def test_each_blocking_operator_is_listed_with_where():
    """A limit over an aggregate over one table, joined to another."""
    top = ORDERS.group_by("cust").aggregate(total=ORDERS.amount.sum()).limit(3)
    both = top.left_join(CUSTOMERS, top.cust == CUSTOMERS.cid).select(top.cust)
    assert refusal(both) == PREFIX + "left join over o, c; fetch over o; aggregate over o"


@pytest.mark.parametrize("name", ["t$delta", "t$DELTA", "T$Delta"])
def test_a_table_named_as_a_change_is_refused(name):
    """#5871: the plan read `t$delta` both as the table and as the changes of `t`."""
    t = ibis.table({"a": "int64", "x": "int64"}, name="t")
    other = ibis.table({"a": "int64", "x": "int64"}, name=name)
    joined = t.join(other, "a").select(t.a, t.x, y=other.x)
    with pytest.raises(ValueError, match=r"(?i)the plan reads t\$delta.*Rename the table"):
        delta_plans(plan_json(connect(), joined))


@pytest.mark.parametrize("column", ["__weight", "__WEIGHT"])
def test_a_column_named_as_the_weight_is_refused(column):
    t = ibis.table({"a": "int64", column: "int64"}, name="t")
    with pytest.raises(ValueError, match="t has a column __weight.*Rename the column"):
        delta_plans(plan_json(connect(), t.filter(t.a > 0)))
    # A result may have one: a view's step does (#5870), and the weight is the last column.
    t = ibis.table({"a": "int64", "x": "int64"}, name="t")
    (plan,) = delta_plans(plan_json(connect(), t.select("a", **{column: t.x})))
    assert json.loads(plan)["relations"][0]["root"]["names"] == ["a", column, "__weight"]
