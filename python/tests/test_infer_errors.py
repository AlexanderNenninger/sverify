"""Inferred preconditions for runtime errors besides overflow: division by
zero, domain errors, casts out of range, string arguments, decimal
precision and date arithmetic. Like #244's bounds, Lean proposes them
(`analysis/Sverify/Analysis/Infer.lean`), the unchanged proof checks them, and they are
checked on the data."""

import functools
from dataclasses import replace

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _pipelines import discharged
from sverify.conditions import ON_DATA, label
from sverify.errors import PreconditionError
from sverify.io import StaticSource

#: These tests are about inferred preconditions: assume them, as before
#: `on_inferred` (#655); `test_on_inferred.py` tests the default.
verify = functools.partial(sv.verify, on_inferred="ignore")
transform = functools.partial(sv.transform, on_inferred="ignore")


T = ibis.table(
    {
        "a": "int64",
        "b": "int64",
        "x": "float64",
        "y": "float64",
        "s": "string",
        "d": "date",
        "big": "decimal(38, 2)",
    },
    name="t",
)


def inferred(report: sv.Report) -> list[str]:
    return [label(c) for cs in report._inferred.values() for c in cs]


@pytest.mark.parametrize(
    ("expr", "conds"),
    [
        (T.select(r=T.a % T.b), ["_.b.isnull() | (_.b != 0)"]),
        # `MIN / -1` is an overflow too: a bound symmetric about 0 rules it out.
        (
            T.select(r=T.a // T.b),
            ["_.a.isnull() | (_.a >= -9 * 10**18)", "_.b.isnull() | (_.b != 0)"],
        ),
        # `b - 1` may overflow too.
        (
            T.select(r=T.a % (T.b - 1)),
            ["_.b.isnull() | (_.b >= -9 * 10**18)", "_.b.isnull() | (_.b != 1)"],
        ),
        (T.select(r=T.x.sqrt()), ["_.x.isnull() | (_.x >= 0.0)"]),
        (T.select(r=T.x.ln()), ["_.x.isnull() | (_.x > 0)"]),
        (T.select(r=T.x.asin()), ["_.x.isnull() | (_.x >= -1.0)", "_.x.isnull() | (_.x <= 1.0)"]),
        (T.select(r=T.x**0.5), ["_.x.isnull() | (_.x >= 0.0)"]),
        (
            T.select(r=T.x.cast("int64")),
            ["_.x.isnull() | (_.x >= -2**63)", "_.x.isnull() | (_.x < 2**63)"],
        ),
        (
            T.select(r=T.a.cast("int32")),
            ["_.a.isnull() | (_.a >= -2**31)", "_.a.isnull() | (_.a < 2**31)"],
        ),
        (T.select(r=ibis.literal("ab").repeat(T.a)), ["_.a.isnull() | (_.a < 2**30)"]),  # pyrefly: ignore
        (
            T.select(r=T.big * 2),
            ["_.big.isnull() | (_.big >= -4 * 10**35)", "_.big.isnull() | (_.big < 5 * 10**35)"],
        ),
        (
            T.select(r=T.d + ibis.interval(days=10)),
            ["_.d.isnull() | (_.d < date(9999, 1, 1))"],
        ),
    ],
    ids=lambda v: v if isinstance(v, str) else None,
)
def test_inferred_preconditions_prove_the_plan(expr, conds):
    report = verify(expr, counterexamples=0)
    # Proved with the inferred preconditions; a case that also assumes a `SUM`
    # fits is `proved_with_checks`.
    assert report.verdict in (sv.Verdict.PROVED, sv.Verdict.PROVED_WITH_CHECKS), str(report)
    assert inferred(report) == conds
    off = verify(expr, counterexamples=0, on_inferred="off")
    assert off.verdict == sv.Verdict.UNPROVED
    assert all(i.hint for i in off.errors)


@pytest.mark.parametrize(
    ("expr", "hint"),
    [
        # Either side finite rules out `∞ / ∞`: no single weakest choice.
        (T.select(r=T.x / T.y), "no single bound rules it out"),
        # An offset from the start or from the end: two incomparable ranges.
        (T.select(r=T.s.substr(T.a)), "no single bound rules it out"),
    ],
)
def test_choices_are_suggested_not_assumed(expr, hint):
    report = verify(expr, counterexamples=0)
    assert report.verdict == sv.Verdict.UNPROVED
    assert any(i.hint and i.hint.startswith(hint) for i in report.errors), report.errors


def test_a_split_hint_is_confirmed():
    """The candidate for `big + big` on DECIMAL(38, 2) splits the range
    rounding inwards (#663), so `-10**36` is out of it and a proof confirms
    it (#688): with it stated, the overflow is ruled out."""
    expr = T.select(r=T.big + T.big)
    [issue] = verify(expr, counterexamples=0).errors
    assert issue.hint is not None and issue.suggested_requires
    again = verify(expr, requires=issue.suggested_requires, counterexamples=0)
    assert again.errors == []


def test_a_hint_no_proof_confirms_is_dropped():
    """#688: a candidate under which the error remains is not shown."""
    from sverify import contracts

    expr = T.select(r=T.big + T.big)
    report = verify(expr, counterexamples=0)
    [issue] = report.errors
    weak = replace(issue, suggested_requires={"t": [_.big >= 0]})
    report = replace(report, issues=[weak if i is issue else i for i in report.issues])

    def once(requires, n):
        return contracts._verify_once(expr, requires, [], None, n, [], None, "portable")

    [dropped] = [i for i in contracts._confirm_hints(report, {}, once).issues if i.error]
    assert dropped.suggested_requires == {} and dropped.hint == weak.unconfirmed


G = T.group_by("s")


@pytest.mark.parametrize(
    ("expr", "conds"),
    [
        # A SUM of integers that are each at least 1 is not 0.
        (G.aggregate(r=T.x.sum() / T.a.sum()), ["_.a.isnull() | (_.a >= 1)"]),
        # A grouped COUNT of a column that is never NULL is at least 1.
        (G.aggregate(r=T.x.sum() / T.b.count()), ["_.b.notnull()"]),
        (G.aggregate(r=T.x.sum() / T.b.nunique()), ["_.b.notnull()"]),
        # A decimal SUM, converted to a double: each value at least 0.01.
        (
            G.aggregate(r=T.x.sum() / T.big.sum().cast("float64")),
            ["_.big.isnull() | (_.big >= 0.01)", "_.big.isnull() | (_.big < 9 * 10**16)"],
        ),
    ],
    ids=["sum", "count", "count distinct", "decimal sum"],
)
def test_a_divisor_that_is_an_aggregate(expr, conds):
    """The inference looks through a divisor's `SUM` or `COUNT`
    (`Infer.pullNe`), and the proof holds with what it proposes."""
    report = verify(expr, counterexamples=0)
    assert inferred(report) == conds
    assert "division by zero" not in [i.kind for i in report.errors]


def test_a_global_count_divisor_gets_no_bound():
    """Without groups an empty input has a COUNT of 0, which no column rules out."""
    report = verify(T.aggregate(r=T.x.sum() / T.b.count()), counterexamples=0)
    [issue] = [i for i in report.errors if i.kind == "division by zero"]
    assert issue.hint is not None and issue.hint.startswith(
        "sverify found no bound on an input column"
    )


@pytest.mark.parametrize(
    ("rows", "cap"), [(2**31 - 1, "2**31 - 1"), (2**31, "2147483648"), (32767, "32767")]
)
def test_a_rank_hint_names_the_row_cap(rows, cap):
    """#4770: the inference's reason for a ranking window's value, in the
    user's terms; a cap of the form 2**k - 1 is written as one."""
    from sverify.contracts import _why_hint

    why = (
        "it reads a row number or rank, which is at most the window input's row count:"
        f" a bound of {rows} rows on that input rules it out"
    )
    assert _why_hint(why, str) == (
        "it reads a row number or rank, which is at most the number of rows the window"
        f" reads: state `sv.max_rows({cap})` on the table it reads"
        " (over a join, caps whose product is at most that)"
    )


def test_a_computed_divisor_gets_no_bound():
    report = verify(T.select(r=T.a % (T.b * T.b)), counterexamples=0, on_inferred="off")
    [issue] = [i for i in report.errors if i.kind == "division by zero"]
    assert issue.hint is not None and issue.hint.startswith(
        "sverify found no bound on an input column"
    )


@transform(requires={"orders": [_.qty >= 0]}, ensures=[])
def unit_price(orders):
    return orders.select(orders.id, price=orders.total // orders.qty)


def test_a_divisor_is_checked_on_the_data():
    rows = {"id": [1, 2], "total": [30, 10], "qty": [3, 2]}
    src = StaticSource(pa.table(rows), name="orders")
    node = src.pipe(unit_price)
    first = node.refresh()[node.name]
    assert discharged(first.preconditions)[("orders", "_.qty.isnull() | (_.qty != 0)")] == ON_DATA
    assert "requires orders: _.qty.isnull() | (_.qty != 0) (inferred, checked on data)" in str(
        first
    )
    zero = StaticSource(pa.table({"id": [1], "total": [5], "qty": [0]}), name="zeros")
    with pytest.raises(
        PreconditionError, match=r"1 row\(s\) of zeros violate _.qty.isnull\(\) \| \(_.qty != 0\)"
    ):
        zero.pipe(unit_price).refresh()


def test_a_decimal_sum_with_scale_zero_is_typed():
    """#1252: `DECIMAL(38, 0) + DECIMAL(38, 0)` was refused as a HUGEINT, its
    inferred bound a whole number past 64 bits. The sum is typed, and the
    possible overflow is the report's issue."""
    t = ibis.table({"a": "decimal(38, 0)", "b": "decimal(38, 0)"}, name="t")
    report = verify(t.select(r=t.a + t.b), counterexamples=0)
    assert [i.kind for i in report.errors] == ["overflow"], report.errors
