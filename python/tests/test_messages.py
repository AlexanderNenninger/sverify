"""Reports and exceptions in the user's terms (#687), and hints that carry
code a proof has checked (#688): one test per message the API critique
quotes (`api-critique/REPORT.md` §1, #686,
https://github.com/AlexanderNenninger/sverify/blob/f89f83d2b3fc71848f9d5de8547475b99523b9b5/api-critique/REPORT.md),
and a test that pastes each hint's code back and verifies again."""

import datetime as dt
import os
import re
import time

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import engine, routes
from sverify.errors import CheckerVersionError, VerificationError


def _needed(report):
    """The labels of `report.needs` per input table."""
    out: dict[str, list[str]] = {}
    for n in report.needs:
        out.setdefault(n.table, []).append(n.label)
    return out


ITEMS = ibis.table(
    {"sku": "int64", "price": "int64", "cost": "int64", "qty": "int64"}, name="items"
)
CLICKS = ibis.table(
    {"user_id": "int64", "ts": "timestamp", "page": "string", "seq": "int64"}, name="clicks"
)
PAYMENTS = ibis.table(
    {"txn_id": "int64", "card": "string", "amount": "int64", "ts": "timestamp"}, name="payments"
)
ORDERS = ibis.table(
    {"order_id": "int64", "customer_id": "int64", "amount": "float64"}, name="orders"
)
CUSTOMERS = ibis.table({"customer_id": "int64", "name": "string"}, name="customers")
READINGS = ibis.table({"sensor": "string", "temp_c": "float64"}, name="readings")


def margins(items: ibis.Table) -> ibis.Table:
    return items.select(
        items.sku,
        margin_pct=(items.price - items.cost) * 100 // items.price,
        revenue=items.price * items.qty,
    )


def sessionize(t: ibis.Table) -> ibis.Table:
    # A BIGINT step: a timestamp lies in 0001 to 9999 by its type (D32), so
    # `ts - lag(ts)` cannot overflow, and `seq - lag(seq)` can.
    prev = t.seq.lag().over(ibis.window(group_by=t.user_id, order_by=t.ts))
    return t.mutate(gap=t.seq - prev)


def double_charges(p: ibis.Table) -> ibis.Table:
    b = p.view()
    j = p.join(b, (p.card == b.card) & (p.ts < b.ts) & (b.ts <= p.ts + ibis.interval(minutes=5)))
    return j.select(first_txn=p.txn_id, dup_txn=b.txn_id, first_ts=p.ts, dup_ts=b.ts)


# -- 1.1: expressions the user wrote -------------------------------------------


def test_a_floor_division_is_one_issue_as_written() -> None:
    """Ibis's `//` is the reference's floor division, `(a + 1) // b - 1` and
    so on: its branches and sub-expressions fold into the expression."""
    report = sv.verify(margins(ITEMS), requires={"items": [_.price > 0]}, on_inferred="off")
    shown = [str(i) for i in report.errors]
    assert shown == [
        "overflow: (price - cost) * 100 // price",
        "overflow: price * qty",
    ], shown
    assert "+ 1" not in report.details() and "- 1)" not in report.details()


def test_a_window_value_is_named_not_numbered() -> None:
    report = sv.verify(sessionize(CLICKS), on_inferred="off")
    assert [str(i) for i in report.errors] == ["overflow: seq - lag(seq)"]
    assert "$" not in report.details()


def test_a_sum_in_sql_is_named_by_its_measure() -> None:
    sql = """
    WITH per AS (SELECT customer_id, sum(amount) AS revenue FROM orders GROUP BY customer_id)
    SELECT customer_id, revenue, rank() OVER (ORDER BY revenue DESC) AS r FROM per
    """
    report = sv.verify(sql, tables={"orders": ORDERS}, requires={"orders": ["amount >= 0"]})
    assert "assumes: sum(amount) stays finite on finite inputs" in report.details()
    assert "$" not in report.details()


NAMED_SUMS = {
    # A double's SUM and AVG, where the lift guards the values under DuckDB's semantics.
    "SELECT k, sum(a) AS s FROM t GROUP BY k": ["sum(a)"],
    "SELECT k, avg(a) AS s FROM t GROUP BY k": ["avg(a)"],
    "SELECT k, sum(a) OVER (PARTITION BY k ORDER BY n) AS s FROM t": ["sum(a)"],
    "SELECT k, sum(n) OVER (PARTITION BY k ORDER BY n) AS s FROM t": ["sum(n)"],
    # Over an aggregate of a subquery, in another column of its input or in the same one.
    "SELECT sum(s) AS q FROM (SELECT k, sum(n) AS s FROM t GROUP BY k)": [
        "sum(n)",
        "sum(sum(n))",
    ],
    "SELECT k, sum(s) AS q FROM (SELECT k, n, sum(n) AS s FROM t GROUP BY k, n) GROUP BY k": [
        "sum(n) or sum(sum(n))"
    ],
    "SELECT sum(c) AS q FROM (SELECT k, count(*) AS c FROM t GROUP BY k)": ["sum(count(*))"],
    "SELECT k, sum(sum(n)) OVER (ORDER BY k) AS s FROM t GROUP BY k": ["sum(n)", "sum(sum(n))"],
    # An expression: the aggregate over it, not the expression alone.
    "SELECT sum(n * 2 + 1) AS s FROM t WHERE n BETWEEN 0 AND 9": ["sum(n * 2 + 1)"],
    "SELECT sum(CASE WHEN k > 1 THEN n END) AS s FROM t": ["sum(CASE WHEN 1 < k THEN n END)"],
    "SELECT sum(CASE WHEN k = 1 THEN n ELSE 0 END) AS s FROM t": [
        "sum(CASE WHEN k = 1 THEN n ELSE 0 END)"
    ],
    # Sums over the same columns, told apart by their literals.
    "SELECT sum(CASE c WHEN 'x' THEN n END), sum(CASE c WHEN 'y' THEN n END) FROM t": [
        "sum(CASE WHEN c = 'x' THEN n END)",
        "sum(CASE WHEN c = 'y' THEN n END)",
    ],
    "SELECT sum(n * 2) AS s, sum(n + 2) AS m FROM t WHERE n BETWEEN 0 AND 9": [
        "sum(n * 2)",
        "sum(n + 2)",
    ],
}


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
@pytest.mark.parametrize("sql", NAMED_SUMS)
def test_an_assumed_overflow_names_the_aggregate(sql, semantics) -> None:
    """The checker names what a SUM adds up by its place in the plan, `$2`, and with the
    lift's guard, `IF (a < infd) THEN a ELSE NULL`: the report names the aggregate (#6351)."""
    t = ibis.table({"k": "int64", "a": "float64", "n": "int64", "c": "string"}, name="t")
    r = sv.verify(
        sql, tables={"t": t}, semantics=semantics, on_inferred="ignore", counterexamples=0
    )
    assert [i.shown for i in r.assumed] == NAMED_SUMS[sql]
    assert "$" not in r.details() and "infd" not in r.details()


NO_SUM_ADDS_IT_UP = {
    # An operation on doubles that a MIN, a MAX or a COUNT reads, beside a SUM over its columns.
    "SELECT k, sum(a - b) FILTER (WHERE o), min(a * b) FROM t GROUP BY k": ["sum(a - b)", "a * b"],
    "SELECT sum(a * 2) FILTER (WHERE o), max(a * 1.5), sum(a * b) FROM t": [
        "sum(a * 2.0)",
        "a * 1.5",
        "sum(a * b)",
    ],
    "SELECT max(a * b), count(a + 2), sum(a / 2) FROM t": ["a * b", "a + 2.0", "sum(a / 2.0)"],
}


@pytest.mark.parametrize("sql", NO_SUM_ADDS_IT_UP)
def test_an_overflow_that_no_sum_adds_up_is_not_named_by_a_sum(sql) -> None:
    t = ibis.table({"k": "int64", "a": "float64", "b": "float64", "o": "boolean"}, name="t")
    r = sv.verify(sql, tables={"t": t}, on_inferred="ignore", counterexamples=0)
    assert [i.shown for i in r.assumed] == NO_SUM_ADDS_IT_UP[sql]


@pytest.mark.parametrize("text", ['a"b', "a\\b", "a\nb", "it's", "$1 THEN $0", '""'])
def test_a_string_in_an_aggregate_reads_as_written(text) -> None:
    """The checker's text escapes a string, and the `avg` beside it reads the same columns."""
    t = ibis.table({"n": "int64", "c": "string"}, name="t")
    case = "CASE WHEN c = '{}' THEN n END".format(text.replace("'", "''"))
    sql = f"SELECT sum({case}) AS s, avg(CASE WHEN c = 'a' THEN n END) AS m FROM t"
    r = sv.verify(sql, tables={"t": t}, on_inferred="ignore", counterexamples=0)
    assert [i.shown for i in r.assumed if i.kind == "SUM overflow"] == [f"sum({case})"]


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
@pytest.mark.parametrize(
    "call",
    ["sum(a / b)", "avg(a * b)", "sum(CASE WHEN NOT(n < 3) THEN a ELSE 0.0 END)", "sum(i * 2)"],
)
def test_an_aggregate_reads_without_the_lift_s_own_cases(call, semantics) -> None:
    """The lift adds a case for a NaN's sign and for the width of an INTEGER."""
    t = ibis.table({"n": "int64", "i": "int32", "a": "float64", "b": "float64"}, name="t")
    sql = f"SELECT {call} AS s, max(a) FROM t WHERE i BETWEEN 0 AND 9"
    r = sv.verify(
        sql, tables={"t": t}, semantics=semantics, on_inferred="ignore", counterexamples=0
    )
    assert call in [i.shown for i in r.assumed], r.assumed


def test_an_aggregate_that_is_not_sure_is_not_named() -> None:
    """`abs` is a case in the checker's text, and two functions read the column."""
    t = ibis.table({"n": "int64"}, name="t")
    r = sv.verify(
        t.aggregate(s=t.n.abs().sum(), m=(t.n.abs() * 2).mean()),
        requires={"t": [_.n.between(0, 9)]},
        on_inferred="ignore",
        counterexamples=0,
    )
    assert r.assumed and all(str(i.shown).startswith("an aggregate of ") for i in r.assumed)


def test_a_sum_with_the_plan_s_own_casts_is_named_by_its_output_column() -> None:
    t = ibis.table({"p": "decimal(15, 2)", "d": "decimal(15, 2)"}, name="t")
    sql = "SELECT sum(p * (1 - d)) AS revenue FROM t"
    r = sv.verify(sql, tables={"t": t}, on_inferred="ignore", counterexamples=0)
    assert "the column revenue" in [i.shown for i in r.assumed], r.assumed


def test_a_sum_whose_values_have_no_name_is_named_by_its_output_column() -> None:
    t = ibis.table({"k": "int64", "n": "int64"}, name="t")
    top = t.group_by("k").aggregate(b=t.n.max() // t.n.min())
    r = sv.verify(top.aggregate(q=top.b.sum()), on_inferred="ignore", counterexamples=0)
    assert [i.shown for i in r.assumed] == ["the column q"], r.assumed


def test_aggregates_over_one_column_are_named_together() -> None:
    expr = READINGS.group_by("sensor").aggregate(
        m=READINGS.temp_c.mean(), s=READINGS.temp_c.std(), lo=READINGS.temp_c.min()
    )
    report = sv.verify(expr, requires={"readings": [_.temp_c.between(-90, 60)]})
    assert "assumes: mean(temp_c) or std(temp_c) stays finite on finite inputs" in report.details()


def test_a_large_double_constant_reads_as_python_writes_it() -> None:
    """#885 finding 1d: `1e302` reads as `1e+302`, not its 303 digits."""
    t = ibis.table({"value": "float64"}, name="s")
    text = sv.verify(t.select(scaled=t.value * 1e302)).details()
    assert "value * 1e+302 stays finite on finite inputs" in text
    assert "000000000" not in text
    # #1997: every double constant, not only the long ones.
    text = sv.verify(t.select(scaled=t.value * 3 + 1)).details()
    assert "value * 3.0 + 1.0 stays finite" in text and ".000000" not in text
    # The plan's literals read exactly, also where `%f` rounds them.
    text = sv.verify(t.select(scaled=t.value * 1e-7 + 0.1234567)).details()
    assert "value * 1e-07 + 0.1234567 stays finite" in text
    text = sv.verify(t.select(scaled=t.value * 3.0000001)).details()
    assert "value * 3.0000001 stays finite" in text
    # Two literals that `%f` prints alike stay as Lean rounded them: `3.0`
    # would read as exact.
    text = sv.verify(t.select(scaled=t.value * 3.0000001 + 3.0)).details()
    assert "value * 3.000000 + 3.000000 stays finite" in text
    # A condition's literal counts too: the transform's 3.0000001 beside a
    # precondition's 3.0 claims neither's text, so no expression reads as the
    # other's value.
    text = sv.verify(
        t.select(scaled=t.value * 3.0000001), requires={"s": [_.value <= 3.0]}
    ).details()
    assert "assumes: value * 3.000000 stays finite" in text
    from sverify._user_text import plan_doubles, pretty

    lit = {"literal": {"fp64": 3.0000001}}
    assert plan_doubles([lit, [{"literal": {"fp64": 3.0}}]]) == {}
    assert plan_doubles([lit, {"literal": {"i64": "3"}}]) == {}
    assert plan_doubles([lit]) == {"3.000000": "3.0000001"}

    # Without the plan's literal, `.000000` proves integral only from 2^33 on.
    assert pretty("(y *. 3.000000d)") == "y * 3.000000"
    assert pretty("(y *. 8589934592.000000d)") == "y * 8589934592.0"
    # A decimal literal keeps its digits, which are its scale.
    assert (
        pretty(
            "(x < 0.000000) or (y *. 2.000000d)", doubles={"0.000000": "1e-07", "2.000000": "2.0"}
        )
        == "(x < 0.000000) or (y * 2.0)"
    )


def test_a_decimal_cast_reads_as_the_cast() -> None:
    report = sv.verify(
        "SELECT order_id, amount::DECIMAL(10,2) AS amt FROM orders", tables={"orders": ORDERS}
    )
    assert [str(i) for i in report.errors] == [
        "cast out of range: CAST(amount AS DECIMAL(10, 2))",
    ]
    assert "TO_DECIMAL" not in report.details()


def test_an_interval_reads_as_written() -> None:
    # A computed timestamp may leave 0001 to 9999 (D32), which its truncation
    # needs a bound for.
    later = PAYMENTS.ts + ibis.interval(minutes=5)
    report = sv.verify(PAYMENTS.select(m=later.truncate("M")))
    assert "inferred from `DATE_TRUNC_month((ts + ibis.interval(minutes=5)))`" in report.details()
    assert "300000000" not in report.details()


def test_conditions_keep_their_short_values() -> None:
    report = sv.verify(
        double_charges(PAYMENTS),
        requires={"payments": [_.ts.notnull(), _.ts < dt.datetime(9999, 1, 1)]},
        ensures=[(_.dup_ts - _.first_ts) <= ibis.interval(seconds=300)],
    )
    text = report.details()
    assert "requires payments: (_.ts < datetime(9999, 1, 1))" in text
    assert "ensures ((_.dup_ts - _.first_ts) <= ibis.interval(seconds=300)): proved" in text
    assert "datetime.datetime" not in text and "<scalar" not in text


# -- 1.3, 1.4: the verdict first, the exception short ---------------------------


def test_a_report_starts_with_its_verdict() -> None:
    proved = sv.verify(ITEMS.select(x=ITEMS.price), ensures=[_.x.isnull() | _.x.notnull()])
    assert str(proved).splitlines()[0] == "proved"
    report = sv.verify(margins(ITEMS), ensures=[_.revenue >= 0], counterexamples=0)
    assert report.details().splitlines()[0] == (
        "NOT proved: 1 of 1 postcondition not proved, 2 possible runtime errors, "
        "1 precondition needed"
    )
    assert report._repr_markdown_().startswith(f"**{report._summary}**")


def test_the_exception_counts_then_lists_one_line_per_finding() -> None:
    t = sv.transform(ensures=[_.revenue >= 0])(margins)
    with pytest.raises(VerificationError) as e:
        t(ITEMS)
    lines = str(e.value).splitlines()
    assert lines[0] == (
        "1 of 1 postcondition not proved, 2 possible runtime errors, 1 precondition needed "
        "(e.report has the details)"
    )
    assert [line.split(":")[0].strip() for line in lines[1:] if not line.startswith("    ")] == [
        "needs",
        "not proved",
        "may fail",
        "may fail",
    ]
    assert "known about the output" not in str(e.value)
    assert "known about the output" in e.value.report.details()
    assert all(len(line) < 400 for line in lines)


def test_the_needs_line_alone_names_on_inferred() -> None:
    t = sv.transform(ensures=[_.revenue >= 0])(margins)
    with pytest.raises(VerificationError) as e:
        t(ITEMS)
    named = [line for line in str(e.value).splitlines() if "on_inferred" in line]
    assert len(named) == 1 and named[0].lstrip().startswith("needs:")
    assert "on_inferred='warn' assumes it instead" in named[0]


def test_the_and_or_hint_appears_once_and_only_for_the_users_and() -> None:
    """The producer writes `//` with an AND; that AND is not the user's."""
    report = sv.verify(margins(ITEMS), counterexamples=0)
    assert "AND or OR" not in report.details()
    t = ibis.table({"qty": "int64", "total": "int64"}, name="t")
    report = sv.verify(t.filter((t.qty != 0) & (t.total // t.qty > 1)))
    assert [h for h in report._hints if "AND or OR" in h] == [
        "`total // qty` is inside an AND or OR you wrote (`&` or `|`), and the proof evaluates "
        "both operands on every row, as DuckDB and Polars do, so a guard in the other operand "
        "does not keep it from raising. Guard the operation itself with "
        "`ibis.cases((_.qty != 0, _.total // _.qty))` (a boolean CASE is evaluated whole, as "
        "AND and OR are), or state the guard as a precondition"
    ]


# -- 1.5: route lines ------------------------------------------------------------


def test_route_lines_lead_with_the_class_in_plain_words() -> None:
    con = sv.connect()
    con.put("t", pa.table({"x": [-7, 7]}))
    t = con.table("t")
    report = sv.verify(t.select(q=t.x // 2), requires={"t": [_.x.between(-100, 100)]})
    report.run(con, "polars")
    report.run(con, "duckdb")
    text = report.details()
    assert "route on polars: shim (integer division rewritten to truncate); evidence" in text
    assert "route on duckdb: exact; evidence proved by Lowering.duckdb_exact" in text
    # The evidence cites its theorems by name; the prose around them stays in the user's terms.
    prose = re.sub(r"proved by [\w.]+(, [\w.]+)*", "proved by", text)
    for internal in ("Lowering", "lower_correct", "polars_engine", "Rel.eval", "Lean"):
        assert internal not in prose
    assert "DuckDB lowering" in report.routes["duckdb"].why


def test_an_observed_route_rounds_its_bound() -> None:
    obs = sv.observation.Lenses(floats=sv.within(abs=1.998402245904532e-07))
    assert routes.observed_text(obs) == "doubles within abs=2e-07"


@pytest.mark.parametrize(
    ("x", "digits", "shown"),
    [
        (1.04e-7, 2, "1.1e-07"),  # to nearest, 1e-07: below the bound
        (2e-07, 2, "2e-07"),
        (9.91e-3, 2, "0.01"),
        (5.4e-7, 1, "6e-07"),
        (0.0, 2, "0"),
        (float("inf"), 2, "inf"),
    ],
)
def test_a_shown_bound_is_never_below_the_bound(x: float, digits: int, shown: str) -> None:
    """#6328: an upper bound is printed rounded up."""
    up = sv.observation.rounded_up(x, digits)
    assert up >= x and f"{up:g}" == shown


def test_every_text_of_a_bound_rounds_up() -> None:
    w = sv.within(abs=1.04e-7, rel=3.21e-9)
    assert routes.observed_text(sv.observation.Lenses(floats=w)) == (
        "doubles within abs=1.1e-07, rel=3.3e-09"
    )
    assert sv.observation._bound_text(sv.within(abs=1.04e-7)) == "1.1e-07"
    assert sv.observation._bound_text(w) == "abs=1.1e-07, rel=3.3e-09"
    assert routes._smallest({"abs": (5.4e-7, True)}) == "sv.within(abs=6e-07)"
    shown = routes._shown_bounds({"abs": (1.1157741e-10, True), "ulps": (3.0, False)})
    assert shown == "abs=1.11578e-10, ulps=3 (tested)"


@pytest.mark.parametrize(
    ("low", "high", "cond", "says"),
    [
        (0, 1.0000005004, _.x <= 1.0, "x is proved to exceed 1 by at most 5.01e-07 "),
        (0.0999999, 5, _.x >= 0.1, "x is proved to fall below 0.1 by at most 1.01e-07 "),
    ],
)
def test_a_bound_missed_by_rounding_says_which_end(low, high, cond, says) -> None:
    """The hint speaks of the end that breaks the comparison alone: `x` may be far
    from the number on the other side (#6328)."""
    t = ibis.table({"x": "float64"}, name="t")
    report = sv.verify(
        t, requires={"t": [_.x >= low, _.x <= high]}, ensures=[cond], counterexamples=0
    )
    assert says in report.details() and "within" not in report.details()


# -- 1.6, 1.7: one spelling, no Lean as the subject ---------------------------


def test_the_ties_note_names_functions_in_the_users_language() -> None:
    sql = "SELECT customer_id, row_number() OVER (ORDER BY amount DESC) AS r FROM orders"
    report = sv.verify(sql, tables={"orders": ORDERS})
    note = next(line for line in report.details().splitlines() if line.startswith("note:"))
    assert "FIRST, LAST, STRING_AGG, MODE, ARG_MIN or ARG_MAX" in note
    assert "group_concat()" not in note and "D24" not in note
    w = ibis.window(order_by=ORDERS.amount)
    report = sv.verify(ORDERS.mutate(r=ibis.row_number().over(w)))
    note = next(line for line in report.details().splitlines() if line.startswith("note:"))
    assert "first(), last(), group_concat()" in note and "STRING_AGG" not in note


def test_no_message_makes_lean_its_subject() -> None:
    report = sv.verify(
        ORDERS.select(x=ORDERS.amount), ensures=[_.x.isnull() | (_.x == _.x)], counterexamples=0
    )
    for c in report.ensures:
        assert not c.why.startswith("Lean")
    c = sv.conditions.Postcondition("(_.x > 1)", False, "TRUE or UNKNOWN")
    assert c.why == "the checker only knows it is TRUE or UNKNOWN"


# -- 1.8: raw exceptions ----------------------------------------------------------


def test_approx_checks_its_condition_when_called() -> None:
    with pytest.raises(TypeError, match=r"sv.approx\(\(_.lo <= _.mean_t\)\): it compares two"):
        sv.approx(_.lo <= _.mean_t)
    assert sv.approx(_.mean_t >= -90).rel == 1e-6


def test_an_ibis_condition_that_does_not_type_check_is_named_in_the_error() -> None:
    expr = double_charges(PAYMENTS)
    cond = _.dup_ts - _.first_ts <= ibis.interval(minutes=5)
    with pytest.raises(sv.errors.ConditionError) as e:
        sv.verify(expr, ensures=[_.first_ts.notnull(), cond])
    (label,) = e.value.errors
    assert label == "((_.dup_ts - _.first_ts) <= ibis.interval(minutes=5))"
    assert "does not type-check: " in str(e.value.errors[label])


def test_an_ibis_condition_on_a_missing_column_is_named_in_the_error() -> None:
    expr = double_charges(PAYMENTS)
    with pytest.raises(sv.errors.ConditionError) as e:
        sv.verify(expr, ensures=[_.zz > 1])
    assert list(e.value.errors) == ["(_.zz > 1)"]
    assert "no column 'zz'" in str(e.value.errors["(_.zz > 1)"])


def test_a_condition_error_names_the_side_and_table_of_each_failure() -> None:
    """#4935 (ruling 495): the same text as a table's precondition and as a
    postcondition, where only the result lacks the column: the failure is the
    output's, at its position, and the message says so."""
    with pytest.raises(sv.errors.ConditionError) as e:
        sv.verify(
            "SELECT x AS y FROM t",
            tables={"t": ibis.schema({"x": "int64"})},
            requires={"t": ["x > 0"]},
            ensures=["y IS NOT NULL", "x > 0"],
        )
    ((side, table, position, label),) = [
        (f.side, f.table, f.position, f.label) for f in e.value.failures
    ]
    assert (side, table, position, label) == ("ensures", None, 1, "x > 0")
    assert "x > 0 (ensures): " in str(e.value) and "requires" not in str(e.value)
    assert list(e.value.errors) == ["x > 0"]


def test_two_failures_with_one_label_both_appear() -> None:
    """Two unreadable conditions with one label, on two tables: `failures` has
    both, each with its table, and `errors` keeps one per label."""
    with pytest.raises(sv.errors.ConditionError) as e:
        sv.verify(
            "SELECT a.x FROM a JOIN b ON a.x = b.x",
            tables={"a": ibis.schema({"x": "int64"}), "b": ibis.schema({"x": "int64"})},
            requires={"a": ["x > 0", "zz > 0"], "b": ["zz > 0"]},
        )
    got = [(f.side, f.table, f.position) for f in e.value.failures]
    assert got == [("requires", "a", 1), ("requires", "b", 0)]
    assert list(e.value.errors) == ["zz > 0"]
    assert "zz > 0 (requires on a)" in str(e.value) and "zz > 0 (requires on b)" in str(e.value)


def test_a_key_is_one_entry_in_the_callers_list() -> None:
    """A failure inside `sv.key` is at the key's own position, and an
    observation in `ensures` counts as an entry (#4935)."""
    with pytest.raises(sv.errors.ConditionError) as e:
        sv.verify(
            "SELECT x FROM t",
            tables={"t": ibis.schema({"x": "int64"})},
            ensures=[sv.equivalent(rows="multiset"), "x > 0", sv.key("zz")],
        )
    assert [(f.side, f.position) for f in e.value.failures] == [("ensures", 2)]


def test_the_keys_of_condition_error_are_spelt_as_checked_condition_label() -> None:
    expr = double_charges(PAYMENTS)
    r = sv.verify(expr, ensures=[_.first_ts.notnull()])
    assert r.ensures[0].label == "_.first_ts.notnull()"
    with pytest.raises(sv.errors.ConditionError) as e:
        sv.verify(expr, ensures=[_.first_ts.notnull(), _.zz.notnull()])
    assert list(e.value.errors) == ["_.zz.notnull()"]


@pytest.mark.parametrize(
    ("kwargs", "condition", "reason"),
    [
        ({"ensures": ["x > 0", "zz > 1"]}, "zz > 1", "Column 'zz' could not be resolved"),
        ({"ensures": ["x >"]}, "x >", "cannot parse the SQL"),
        ({"requires": {"t": ["zz > 1"]}, "ensures": ["x > 0"]}, "zz > 1", "zz"),
        ({"ensures": ["md5(x) > 1"]}, "md5(x) > 1", "not supported"),
    ],
)
def test_a_condition_verify_cannot_read_names_itself(kwargs, condition, reason) -> None:
    """#699: an unknown column, SQL that does not parse and a construct the lift
    does not read each raise `ConditionError`, keyed by the condition; the
    query itself reads fine."""
    tables = {"t": {"x": "BIGINT"}}
    assert sv.verify("select x from t", tables=tables).verdict is sv.Verdict.PROVED
    with pytest.raises(sv.errors.ConditionError) as e:
        sv.verify("select x from t", tables=tables, **kwargs)
    assert list(e.value.errors) == [condition]
    assert reason in str(e.value.errors[condition])
    assert isinstance(e.value, sv.errors.UnsupportedError)
    assert "the query is not refused" in str(e.value)


def test_every_unreadable_condition_is_named_at_once() -> None:
    with pytest.raises(sv.errors.ConditionError) as e:
        sv.verify(
            "select x from t",
            tables={"t": {"x": "BIGINT"}},
            requires={"t": ["qq > 0"]},
            ensures=["x > 0", "zz > 1", "md5(x) > 1"],
        )
    assert list(e.value.errors) == ["qq > 0", "zz > 1", "md5(x) > 1"]


def test_a_stale_checker_build_says_so(tmp_path, monkeypatch) -> None:
    binary = tmp_path / ".lake" / "build" / "bin" / "substrait-check"
    binary.parent.mkdir(parents=True)
    binary.write_text("")
    src = tmp_path / "SubstraitLean" / "Parse.lean"
    src.parent.mkdir()
    src.write_text("")
    old = time.time() - 3600
    os.utime(binary, (old, old))
    assert "older than this sverify" in (engine.stale_checker(binary) or "")
    monkeypatch.setattr(engine, "checker_path", lambda: binary)
    err = engine.checker_failed("--contract", "error: division_type = [FLOOR] is not supported")
    assert isinstance(err, CheckerVersionError)
    assert "lake build substrait-check" in str(err) and "FLOOR" in str(err)
    os.utime(binary, None)
    assert engine.stale_checker(binary) is None
    assert isinstance(engine.checker_failed("--contract", "boom"), ValueError)


# -- #688: every hint carries code a proof checked -------------------------------


def test_a_key_lost_through_a_self_join_is_not_advice_to_declare_it() -> None:
    report = sv.verify(
        double_charges(PAYMENTS),
        requires={"payments": [sv.unique("txn_id"), _.ts < dt.datetime(9999, 1, 1)]},
        ensures=[sv.unique("dup_txn")],
    )
    (c,) = report.unproved
    assert c.why == (
        "the preconditions do not make it a key: `dup_txn` comes from payments.txn_id, whose "
        "key unique(txn_id) is lost on the way: a join, a union or an UNNEST can repeat a value"
    )
    assert "sv.unique('dup_txn')" not in report.details()


def test_a_key_lost_through_a_join_names_the_input_that_has_it() -> None:
    sql = (
        # Each order repeats its customer: the key of customers is lost.
        "SELECT c.customer_id, c.name FROM orders o JOIN customers c "
        "ON c.customer_id = o.customer_id"
    )
    report = sv.verify(
        sql,
        tables={"orders": ORDERS, "customers": CUSTOMERS},
        requires={"customers": [sv.unique("customer_id")]},
        ensures=[sv.unique("customer_id")],
    )
    (c,) = report.unproved
    assert (
        "`customer_id` comes from customers.customer_id, whose key unique(customer_id) is lost"
        in c.why
    )


def test_a_key_hint_is_declared_only_where_it_proves_the_key() -> None:
    report = sv.verify(ORDERS.select("order_id", "amount"), ensures=[sv.unique("order_id")])
    (c,) = report.unproved
    assert c.why.endswith("declare `sv.unique('order_id')` in the requires of 'orders'")
    again = sv.verify(
        ORDERS.select("order_id", "amount"),
        requires={"orders": [sv.unique("order_id")]},
        ensures=[sv.unique("order_id")],
    )
    assert again.verdict == sv.Verdict.PROVED


def test_a_null_output_is_allowed_not_declared_not_null() -> None:
    expr = READINGS.group_by("sensor").aggregate(sd_t=READINGS.temp_c.std())
    req = {"readings": [_.temp_c.between(-90, 60), _.sensor.notnull()]}
    report = sv.verify(expr, requires=req, ensures=[_.sd_t >= 0], counterexamples=0)
    (c,) = report.unproved
    assert "NOT NULL in the schema" not in c.why
    m = re.search(r"state `(.*)`$", c.why)
    assert m is not None
    code = m[1]
    assert code == "((_.sd_t >= 0) | _.sd_t.isnull())"
    assert (
        sv.verify(expr, requires=req, ensures=[eval(code)]).verdict == sv.Verdict.PROVED_WITH_CHECKS
    )


def test_the_and_or_guard_proves_when_pasted() -> None:
    t = ibis.table({"qty": "int64", "total": "int64"}, name="t")
    req = {"t": [_.total.between(0, 1000)]}
    per = ibis.cases((t.qty != 0, t.total // t.qty))
    guarded = t.filter((t.qty != 0) & (per > 1))  # type: ignore[operator]
    report = sv.verify(guarded, requires=req, on_inferred="error")
    assert not any(i.kind == "division by zero" for i in report.errors)
    assert not _needed(report)


def test_the_window_hint_bounds_the_column_it_reads() -> None:
    report = sv.verify(sessionize(CLICKS), on_inferred="off")
    (issue,) = report.errors
    assert issue.hint is not None
    assert issue.hint.startswith("bound the columns it reads: state `(_.seq >= ")
    assert "window function" not in issue.hint


def test_the_ties_hint_names_a_key_that_determines_the_result() -> None:
    w = ibis.window(group_by=ORDERS.customer_id, order_by=ORDERS.amount)
    expr = ORDERS.mutate(r=ibis.row_number().over(w))
    report = sv.verify(expr)
    assert report.ties == {"orders": ["unique(customer_id, amount)"]}
    assert "declare `unique(customer_id, amount)` in the requires of 'orders'" in report.details()
    again = sv.verify(expr, requires={"orders": [sv.unique("customer_id", "amount")]})
    assert again.deterministic


HINTED = [
    pytest.param(lambda: (margins(ITEMS), {"items": [_.price > 0]}), id="margins"),
    pytest.param(lambda: (sessionize(CLICKS), {}), id="window"),
    pytest.param(
        lambda: (ITEMS.select(x=ITEMS.price * ITEMS.qty + ITEMS.cost), {"items": []}),
        id="product",
    ),
    pytest.param(
        lambda: (ITEMS.select(x=ITEMS.price + 1), {"items": [_.price >= 0]}), id="increment"
    ),
]

_CODE = re.compile(r"((?:`[^`]+`(?:, )?)+) in the requires of '(\w+)'")


def _pasted(hint: str) -> dict[str, list]:
    """The conditions a hint proposes, read back as a user pastes them."""
    found: dict[str, list] = {}
    for codes, table in _CODE.findall(hint):
        for code in re.findall(r"`([^`]+)`", codes):
            env = {"_": _, "datetime": dt.datetime, "date": dt.date, "sv": sv, "ibis": ibis}
            found.setdefault(table, []).append(eval(code, env))
    return found


@pytest.mark.parametrize("case", HINTED)
def test_every_hint_removes_its_issue_when_pasted(case) -> None:
    """#688: the code each hint proposes, pasted into `requires`, makes its
    issue go away."""
    expr, requires = case()
    report = sv.verify(expr, requires=requires, on_inferred="off", counterexamples=0)
    hinted = [(i, i.hint) for i in report.errors if i.hint and "in the requires of" in i.hint]
    assert hinted, report
    for issue, hint in hinted:
        pasted = {t: list(cs) for t, cs in requires.items()}
        for t, cs in _pasted(hint).items():
            pasted.setdefault(t, []).extend(cs)
        again = sv.verify(expr, requires=pasted, on_inferred="off", counterexamples=0)
        assert (issue.kind, str(issue)) not in {(i.kind, str(i)) for i in again.errors}, issue.hint


def test_a_report_names_the_parameter_not_the_upstream_node():
    # `downstream(orders)` is fed by the transform `latest`: the report says
    # `requires orders`, the name in its own `requires`, not `requires latest` (#1485).
    @sv.transform(requires={"rows": [_.amount >= 0]}, ensures=[_.total >= 0])
    def latest(rows):
        return rows.group_by("id").aggregate(total=rows.amount.sum())

    @sv.transform(requires={"orders": [_.total >= 0]}, ensures=[])
    def downstream(orders):
        return orders.select("id", dbl=orders.total * orders.total)

    raw = ibis.table({"id": "int64", "amount": "int64"}, name="raw")
    with pytest.raises(VerificationError) as caught:
        downstream(latest(raw))
    text = caught.value.report.details()
    assert "requires orders: (_.total >= 0)" in text
    assert "requires latest" not in text


def test_str_is_the_plain_contract_and_details_the_full_text():
    # `print(report)` says what holds, what each run checks and what is not
    # proved; the semantics and the evidence per engine are in `details()` (#1485).
    @sv.transform(
        requires={"orders": [_.amount >= 0, _.amount < 10**9, sv.unique("id")]},
        ensures=[_.total >= 0, _.total < 10],
        on_unproved="warn",
    )
    def totals(orders):
        return orders.group_by("id").aggregate(total=orders.amount.sum())

    raw = ibis.table({"id": "int64", "amount": "int64"}, name="raw")
    with pytest.warns(sv.errors.UnprovedWarning):
        totals(raw)
    report = totals.report
    assert report is not None
    lines = str(report).splitlines()
    assert lines[0].startswith("NOT proved")
    assert "The output guarantees:" in lines and "  total ≥ 0" in lines
    assert "Each run checks on the data:" in lines and "  orders: no two rows share id" in lines
    assert "Not proved:" in lines and any("total < 10" in line for line in lines)
    assert not any(line.startswith(("semantics:", "evidence:", "route on")) for line in lines)
    full = report.details().splitlines()
    assert "semantics: portable" in full
    assert "requires orders: unique(id)" in full
