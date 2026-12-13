"""Conditions are matched by what they state, never by their label (#3087).

A callable's label is its name, so every lambda is `<lambda>` and the
closures of one factory share a name. Each test here held a false
precondition as established because another condition with the same label
was: proved from metadata, memoized, already required, or guaranteed
upstream."""

from collections.abc import Iterator

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import contracts
from sverify.contracts import Fact, discharge
from sverify.engine import Connection
from sverify.errors import CompositionError, PreconditionError
from sverify.incremental import Pipeline

#: True of the one row of `con`'s orders: metadata a table format would carry.
NOT_NULL = [Fact("x IS NOT NULL", "Delta constraint")]


def at_least(n: int):
    """A precondition factory: each closure is named `cond`."""

    def cond(t):
        return t.x >= n

    return cond


@pytest.fixture
def con() -> Iterator[Connection]:
    """One order, `x = 5`, with the metadata fact `x IS NOT NULL`."""
    con = sv.connect()
    con.put("orders", pa.table({"x": pa.array([5], pa.int64())}))
    contracts.register_facts(con, "orders", NOT_NULL)
    yield con
    contracts.register_facts(con, "orders", None)


def test_discharge_checks_a_callable_that_shares_a_proved_ones_label(con) -> None:
    # The first is proved from the fact; the second, also `<lambda>`, is not.
    conds = [lambda t: t.x.notnull(), lambda t: t.x > 100]
    with pytest.raises(PreconditionError, match=r"1 row\(s\) of orders violate <lambda>"):
        discharge(con.table("orders"), "orders", conds, None, NOT_NULL, "row(s) of orders")


def test_a_proof_from_metadata_is_not_reused_for_another_closure(con) -> None:
    # `_prove_from` memoizes per table: `at_least(0)` is proved from the
    # fact `x >= 0`, and `at_least(100)`, also named `cond`, is checked.
    contracts.register_facts(con, "orders", [Fact("x >= 0", "Delta constraint")])
    low = sv.transform(requires={"orders": [at_least(0)]})(lambda orders: orders)
    high = sv.transform(requires={"orders": [at_least(100)]})(lambda orders: orders)
    contracts._proved_from.clear()
    low(con.table("orders"))
    with pytest.raises(PreconditionError, match=r"1 row\(s\) of orders violate cond"):
        high(con.table("orders"))


def test_a_pipeline_checks_a_new_callable_with_a_known_label() -> None:
    con = sv.connect()
    con.put("orders", pa.table({"x": pa.array([5], pa.int64())}))
    pipe = Pipeline(con)
    pipe._check_requires({"orders": [lambda t: t.x >= 0]})
    with pytest.raises(PreconditionError, match=r"1 row\(s\) of orders violate <lambda>"):
        pipe._check_requires({"orders": [lambda t: t.x > 100]})


def test_a_link_is_proved_not_matched_by_label() -> None:
    con = sv.connect()
    con.put("orders", pa.table({"x": pa.array([5], pa.int64())}))

    @sv.transform(requires={"orders": ["x >= 0", "x IS NOT NULL"]}, ensures=[at_least(0)])
    def up(orders):
        return orders.select("x")

    @sv.transform(requires={"t": [at_least(100)]}, ensures=["x >= 0"])
    def down(t):
        return t.select("x")

    with pytest.raises(CompositionError, match="down needs cond"):
        down(up(con.table("orders")))


def _table():
    con = sv.connect()
    con.put("t", pa.table({"x": pa.array([5], pa.int64())}))
    return con.table("t")


def test_two_conditions_with_one_label_are_refused() -> None:
    with pytest.raises(ValueError, match="both labelled 'cond'"):
        sv.transform(requires={"orders": [at_least(0), at_least(100)]})(lambda orders: orders)
    t = _table()
    with pytest.raises(ValueError, match="in ensures are both labelled '<lambda>'"):
        sv.verify(t, ensures=[lambda t: t.x >= 0, lambda t: t.x > 100])


def test_one_condition_twice_is_not_two() -> None:
    # The same deferred written twice, or the same function, states one thing.
    t = _table()
    same = at_least(0)
    report = sv.verify(t, requires={"t": [_.x >= 0, _.x >= 0, same, same]}, ensures=[_.x >= 0])
    assert report.verdict == sv.Verdict.PROVED


def test_a_pipeline_refuses_two_conditions_with_one_label() -> None:
    con = sv.connect()
    con.put("orders", pa.table({"x": pa.array([5], pa.int64())}))
    with pytest.raises(ValueError, match="both labelled '<lambda>'"):
        Pipeline(con)._check_requires({"orders": [lambda t: t.x >= 0, lambda t: t.x > 1]})


def test_a_deferred_literal_is_keyed_by_its_type() -> None:
    """`2**53` and `2.0**53` are equal in Python and differ on an integer
    column: 2**53 + 1 exceeds the integer and not the double it rounds to."""
    from ibis import _

    from sverify.conditions import condition_key

    assert condition_key(_.x > 2**53) != condition_key(_.x > 2.0**53)
    assert condition_key(_.x == 1) != condition_key(_.x == True)  # noqa: E712
    assert condition_key(_.x > 2**53) == condition_key(_.x > 2**53)


def test_a_stable_text_names_one_condition() -> None:
    """`condition_text`, which a sink records (#3688): equal texts mean equal
    conditions, so the cases `condition_key` tells apart get other texts or
    none."""
    from sverify.conditions import condition_text

    # Two lambdas, and two closures of one factory, have no stable text.
    assert condition_text(lambda t: t.x > 0) is None
    assert condition_text(at_least(0)) is None and condition_text(at_least(100)) is None
    # A literal's type is part of what a deferred states.
    exact, rounded = condition_text(_.x > 2**53), condition_text(_.x > 2.0**53)
    assert exact is not None and rounded is not None and exact != rounded
    assert condition_text(_.x > 2**53) == exact
    # A deferred over a callable or an Ibis value prints no value.
    from ibis.common.deferred import deferred

    assert condition_text(deferred(lambda t: t.x) > 0) is None
    assert condition_text("x > 0") != condition_text(_.x > 0)
    assert condition_text(sv.max_rows(2)) != condition_text(sv.max_rows(3))
