"""Counterexamples for unproved postconditions (`sverify.counterexample`).

Each counterexample is checked independently of Lean: its tables meet the
preconditions and the transformation breaks the postcondition on DuckDB.
"""

import ibis
import pytest
from ibis import _

import sverify as sv
from sverify.counterexample import Counterexample
from sverify.errors import VerificationError
from sverify.report import violations
from sverify_dev.examples import customers, orders


def left(o, c):
    return o.left_join(c, o.customer == c.name).select(o.id, c.city)


UNPROVABLE = [
    (lambda o, c: o.select(o.id, total=o.amount + 1), {"orders": [_.amount >= 0]}, _.total > 5),
    (lambda o, c: o.select(t=o.amount + 1), {}, _.t.notnull()),
    (lambda o, c: o.filter(o.amount > 10).select("amount"), {}, _.amount == 11),
    (lambda o, c: o.filter(o.amount > 10).select("amount"), {}, _.amount == 5),
    (left, {"customers": [_.city.notnull()]}, _.city.notnull()),
    (lambda o, c: o.filter(o.amount > 10), {}, sv.unique("id")),
    (left, {"orders": [sv.unique("id")]}, sv.unique("id")),
    (lambda o, c: o.filter(o.customer == "ada").select("id", "customer"), {}, _.customer != "ada"),
    # The foreign key holds in the counterexample: a matching customer with no city, or no customer.
    (left, {"orders": [sv.references("customer", to=("customers", "name"))]}, _.city.notnull()),
]


def bound(cex: Counterexample) -> dict:
    con = sv.connect()
    schemas = {"orders": orders.schema(), "customers": customers.schema()}
    for name, schema in schemas.items():
        con.create(name, schema, cex.tables.get(name, []))
    return {name: con.table(name) for name in schemas}


@pytest.mark.parametrize(("transform", "requires", "ensures"), UNPROVABLE)
def test_unprovable_postconditions_have_a_counterexample(transform, requires, ensures):
    report = sv.verify(transform(orders, customers), requires=requires, ensures=[ensures])
    [cond] = report.ensures
    assert not cond.proved
    cex = cond.counterexample
    assert cex is not None, str(report)
    # Independently of Lean: the inputs meet the preconditions...
    tables = bound(cex)
    for name, conds in requires.items():
        for c in conds:
            assert violations(tables[name], c) == 0, (name, c)
    # ...and the output breaks the postcondition.
    assert violations(transform(tables["orders"], tables["customers"]), ensures) > 0
    assert str(cex) in str(report)


def test_counterexamples_are_shrunk():
    report = sv.verify(orders.select(t=orders.amount + 1), ensures=[_.t.notnull()])
    cex = report.ensures[0].counterexample
    assert cex is not None
    assert cex.tables["orders"] == [(0, "", None)]
    assert str(cex) == "orders(id, customer, amount) = [(0, '', None)] gives (t) = [(None,)]"


def test_constants_guide_the_search():
    # Only 41 breaks the condition: the search tries the plan's constants and
    # their neighbours.
    expr = orders.filter(orders.amount > 40).select("amount")
    cex = sv.verify(expr, ensures=[_.amount != 41]).ensures[0].counterexample
    assert cex is not None and cex.output == [(41,)]


def test_doubles_strings_and_timestamps():
    t = ibis.table({"x": "float64", "s": "string", "ts": "timestamp"}, name="t")
    report = sv.verify(
        t.filter(t.x > 2.5).select("x", "s", "ts"),
        ensures=[_.x > 3.0, _.s != "b", _.ts.notnull()],
    )
    assert all(c.counterexample is not None for c in report.ensures), str(report)


def test_none_when_proved_or_not_searched():
    report = sv.verify(orders.filter(orders.amount > 10), ensures=[_.amount > 10])
    assert report.ensures[0].proved and report.ensures[0].counterexample is None
    report = sv.verify(orders.select(t=orders.amount + 1), ensures=[_.t > 5], counterexamples=0)
    assert report.ensures[0].counterexample is None


def test_no_counterexample_for_a_true_but_unproved_postcondition():
    # True on every input, but the intervals can't show it: the search finds
    # nothing, which says nothing.
    report = sv.verify(
        orders.select(t=orders.amount * orders.amount),
        requires={"orders": [_.amount.notnull()]},
        ensures=[_.t >= 0],
    )
    assert not report.ensures[0].proved
    assert report.ensures[0].counterexample is None


def test_verification_errors_show_the_counterexample():
    @sv.transform(requires={"orders": [_.amount >= 0]}, ensures=[_.total > 5])
    def plus_one(orders):
        return orders.select(orders.id, total=orders.amount + 1)

    with pytest.raises(VerificationError, match="counterexample: orders"):
        plus_one(orders)
    report = plus_one.report
    assert report is not None
    assert "fails on `orders(id, customer, amount)" in report._repr_markdown_()


def test_a_date_in_the_output_prints_as_a_date_like_the_input():
    """`Rel.eval` counts a date in days: the output showed `0` beside the
    input's `datetime.date(1970, 1, 1)` (#1485)."""
    import datetime as dt

    t = ibis.table({"id": "int64", "d": "date"}, name="orders")

    def f(orders):
        return orders.select("id", "d")

    report = sv.verify(f(t), requires={"orders": [_.id >= 0]}, ensures=[_.d >= dt.date(2024, 6, 1)])
    text = str(report.unproved[0].counterexample)
    assert text.count("datetime.date(1970, 1, 1)") == 2


def test_a_date_in_a_sql_output_prints_as_a_date_too():
    """The dbt path checks SQL: its counterexample showed `order_date = 0` (#1485)."""
    report = sv.verify(
        "SELECT id, d FROM orders",
        tables={"orders": {"id": "int64", "d": "date"}},
        ensures=["d >= DATE '2024-06-01'"],
    )
    assert str(report.unproved[0].counterexample).count("datetime.date(1970, 1, 1)") == 2


def test_a_proved_sql_verify_reads_no_output_types(monkeypatch: pytest.MonkeyPatch) -> None:
    """The output's types only print a counterexample: a proof that searches
    none never reads them, and a search reads them once (#3588)."""
    from sverify import contracts

    calls: list[object] = []
    real = contracts._output_types

    def counted(*args: object) -> object:
        calls.append(args[0])
        return real(*args)  # pyrefly: ignore[bad-argument-type]

    monkeypatch.setattr(contracts, "_output_types", counted)
    tables = {"orders": {"id": "int64", "d": "date"}}
    proved = sv.verify("select count(*) as n from orders", tables=tables, ensures=["n >= 0"])
    assert proved.verdict == sv.Verdict.PROVED and calls == []
    searched = ["d >= DATE '2024-06-01'", "id >= 0"]
    report = sv.verify("select id, d from orders", tables=tables, ensures=searched)
    assert len(report.unproved) == 2 and len(calls) == 1


def test_a_counterexample_meets_a_composite_foreign_key_on_one_row():
    """The search reads the checker's entries, lists of positions: a row
    meets the key when one referenced row has all its parts, or one part is
    NULL (#2223)."""
    from sverify.counterexample import _Search

    s = _Search({}, [], {}, {}, lambda t: True, {}, {"o": [[[0, 1], "p", [0, 1]]]})
    p = [(1, "a"), (2, "b")]
    assert s.admissible({"o": [(1, "a"), (None, "b")], "p": p})
    assert not s.admissible({"o": [(1, "b")], "p": p})


# The search's tables meet every table condition of `requires` (#4475 X30, #4502 Z33).
_CAPPED = [
    (
        {"x": "int64"},
        lambda t: t.aggregate(s=t.x.min() - t.x.max()),
        {"t": [_.x.notnull(), sv.max_rows(1)]},
    ),
    (
        {"g": "int64", "x": "int64"},
        lambda t: t.group_by("g").aggregate(s=t.x.min() - t.x.max()),
        {"t": [_.x.notnull(), sv.rows_per("g", at_most=1)]},
    ),
    (
        {"lo": "int64", "hi": "int64"},
        lambda t: t.filter((t.lo == 0) & (t.hi > 0)).aggregate(s=ibis._.lo.count() * 2 - 1),
        {"t": [sv.non_overlapping("lo", "hi")]},
    ),
]


@pytest.mark.parametrize(("columns", "transform", "requires"), _CAPPED)
def test_the_search_keeps_the_row_caps_ranges_and_per_key_limits(columns, transform, requires):
    """The false postcondition `s == 0` (or `s <= 1`) fails only on a table that
    breaks the declared cap, so none is reported."""
    t = ibis.table(columns, name="t")
    ensures = [_.s == 0] if "x" in columns else [_.s <= 1]
    report = sv.verify(transform(t), requires=requires, ensures=ensures)
    [cond] = report.ensures
    assert not cond.proved
    assert cond.counterexample is None, str(cond.counterexample)


def test_the_search_keeps_a_precondition_on_arrival():
    """On a snapshot `arrives_within` only forbids a NULL time."""
    t = ibis.table({"ts": "timestamp"}, name="t")
    report = sv.verify(
        t.select("ts"),
        requires={"t": [sv.arrives_within("ts", "PT1H")]},
        ensures=[_.ts.notnull()],
    )
    [cond] = report.ensures
    assert not cond.proved
    assert cond.counterexample is None, str(cond.counterexample)


def test_a_candidate_that_raises_is_no_counterexample():
    """`Rel.eval` has a value (NULL) where the portable semantics raises:
    the counterexample's `evaluate` runs the `--raises` guard (#4441 W38,
    #4475 X31)."""
    import json

    from sverify._lean_eval import LeanRaised
    from sverify.counterexample import evaluate
    from sverify.engine import plan_json_over

    t = ibis.table({"x": "int64"}, name="t")
    big = 2**63 - 1
    plan = json.loads(plan_json_over({"t": t.schema()}, t.select(y=t.x + big)))
    with pytest.raises(LeanRaised, match="wraps"):
        evaluate(plan, {"t": [(1,)]})
    assert evaluate(plan, {"t": [(0,)]}) == [(big,)]
    report = sv.verify(t.select(y=t.x + big), requires={"t": [_.x.notnull()]}, ensures=[_.y > 0])
    [cond] = report.ensures
    assert cond.counterexample is None, str(cond.counterexample)


def test_a_computed_timestamp_beyond_the_calendar_is_shown_not_raised():
    """`_as_values` read a timestamp count past year 9999 as a datetime
    (`OverflowError`, #4475 X33)."""
    from sverify.counterexample import _as_values

    ts = ibis.dtype("timestamp")
    out = _as_values((2**62, 0), [ts, ts])
    assert out[0] == "<out of calendar: 4611686018427387904 µs>"
    assert (
        repr(out)
        == "(<out of calendar: 4611686018427387904 µs>, datetime.datetime(1970, 1, 1, 0, 0))"
    )
    assert (
        _as_values((2**70,), [ibis.dtype("timestamp(9)")])[0]
        == "<out of calendar: 1180591620717411303424 ns>"
    )
    assert _as_values((2**40,), [ibis.dtype("date")])[0] == "<out of calendar: 1099511627776 days>"
    from sverify.report_json import _value

    assert _value(out) == ["<out of calendar: 4611686018427387904 µs>", "1970-01-01T00:00:00"]


def test_distinct_float_keys_are_not_a_repeated_key():
    """Lean prints a double with six decimals: `1.5e-7` and `0.0` both read
    `0.000000`, though the keys differ (#4475 X32)."""
    t = ibis.table({"x": "float64"}, name="t")
    report = sv.verify(
        t.select(y=t.x * 1e-7), requires={"t": [sv.unique("x")]}, ensures=[sv.unique("y")]
    )
    [cond] = report.ensures
    assert not cond.proved
    assert cond.counterexample is None, str(cond.counterexample)
