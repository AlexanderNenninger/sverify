"""Messages a user reads (#1485 item 21): column names where Lean numbers
columns, contradictory `requires`, a suggestion for a misspelt column."""

import ibis
import pytest
from ibis import _

import sverify as sv
from sverify._vacuity import contradictions

pytestmark = pytest.mark.backend("duckdb")

ORDERS = ibis.table({"order_id": "!int64", "amount": "!int64", "p": "!float64"}, name="orders")
SCHEMA = {"orders": ibis.schema({"order_id": "!int64", "amount": "!int64"})}


def test_an_overflow_after_an_aggregate_names_the_measure():
    t = ORDERS.group_by("order_id").agg(t=ORDERS.amount.sum() * 2 + 1)
    report = sv.verify(t, ensures=[])
    assert "$" not in str(report)
    assert "overflow: sum(amount) * 2 + 1" in str(report)


def test_an_overflow_over_a_column_that_never_reaches_the_output_names_what_it_computes():
    """`a` is computed by one project, read by the next and dropped by the last:
    the plan never names it, so the message shows `amount * 2`, not `$2`."""
    t = ORDERS.mutate(a=ORDERS.amount * 2).mutate(b=_.a * 3 + 1).select("order_id", y="b")
    assert "inferred from `amount * 2 * 3 + 1` (overflow" in str(sv.verify(t, ensures=[]))


def test_an_earlier_relation_with_the_same_operator_does_not_rename_the_column():
    """`amount * 2` and `a * 3` are both `x * literal`: told apart by the literal."""
    t = (
        ORDERS.mutate(a=ORDERS.amount * 2)
        .select("order_id", "a")
        .mutate(b=_.a * 3 + 1)
        .select("order_id", y="b")
    )
    report = str(sv.verify(t, ensures=[]))
    assert "$" not in report
    assert "inferred from `amount * 2 * 3 + 1` (overflow" in report


@pytest.mark.parametrize(
    ("requires", "vacuous"),
    [
        ([_.amount > 5, _.amount < 3], True),
        ([_.amount > 5, _.amount < 6], True),  # no integer between
        ([_.amount >= 5, _.amount <= 5], False),
        ([_.p > 1.0, _.p < 1.0], True),
        ([_.p > 1.0, _.p < 1.5], False),
        ([_.amount > 5], False),
        ([_.amount == 3, _.amount > 3], True),
    ],
)
def test_requires_that_no_row_meets_are_flagged(requires, vacuous):
    t = ORDERS.select(ORDERS.order_id, y=ORDERS.amount)
    report = sv.verify(t, requires={"orders": requires}, ensures=[_.y > 0])
    flagged = [n for n in report._all_hints() if "contradict" in n]
    assert bool(flagged) is vacuous, report
    if vacuous:
        assert "no row meets them" in flagged[0]


def test_an_empty_input_does_not_make_every_ensures_hold():
    """A global aggregate over no rows is still one row: `count` is 0, so `n >= 1` is not
    proved, and the hint does not say every ensures holds (X42)."""
    t = ORDERS.aggregate(n=ORDERS.amount.count())
    report = sv.verify(t, requires={"orders": [_.amount > 5, _.amount < 3]}, ensures=[_.n >= 1])
    assert report.verdict == sv.Verdict.UNPROVED, report
    flagged = [n for n in report._all_hints() if "contradict" in n]
    assert flagged
    assert "every ensures holds" not in flagged[0]


def test_contradictory_sql_requires_are_flagged():
    report = sv.verify(
        "SELECT order_id, amount AS y FROM orders",
        tables=SCHEMA,
        requires={"orders": ["amount > 5", "amount < 3"]},
        ensures=["y > 0"],
    )
    assert any("`amount`" in n and "contradict" in n for n in report._all_hints())


def test_double_literals_that_round_to_one_value_are_no_contradiction():
    """#4475 X43: a DOUBLE column compares with the double a literal rounds
    to, so `p >= 0.10000000000000001` and `p <= 0.1` meet at 0.1."""
    schema = {"t": ibis.schema({"p": "float64", "f": "float32"})}
    assert contradictions({"t": ["p >= 0.10000000000000001", "p <= 0.1"]}, schema) == []
    assert contradictions({"t": ["p > 0.10000000000000001", "p <= 0.1"]}, schema) != []
    # A float32 is flagged only where every reading of the literals is empty.
    assert contradictions({"t": ["f >= 0.1000000001", "f <= 0.1"]}, schema) == []
    assert contradictions({"t": ["f > 1", "f < 0"]}, schema) != []


def test_a_literal_past_the_float_range_gets_no_hint():
    """A literal a DOUBLE or a float32 can't hold rounds to an infinity,
    which the hint doesn't compare: no hint, and no error."""
    schema = {"t": ibis.schema({"p": "float64", "f": "float32"})}
    assert contradictions({"t": ["p > 1e400"]}, schema) == []
    assert contradictions({"t": ["f < 1e39"]}, schema) == []


def test_a_condition_the_check_cannot_read_is_not_flagged():
    assert contradictions({"orders": [_.amount + 1 > 5, "amount % 2 = 0"]}, SCHEMA) == []


def test_a_misspelt_column_in_requires_gets_a_suggestion():
    with pytest.raises(
        sv.errors.ConditionError, match=r"no column 'amout'; did you mean 'amount'\?"
    ):
        sv.verify(ORDERS, requires={"orders": [_.amout > 5]}, ensures=[])


def test_a_misspelt_column_in_sql_gets_a_suggestion():
    with pytest.raises(sv.errors.UnsupportedError, match=r"did you mean 'amount'\?"):
        sv.verify("SELECT amout FROM orders", tables=SCHEMA, ensures=[])
