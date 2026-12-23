"""Conditions refuse the arguments they cannot honour when they are built
(#4502 Z82, Z85, Z86)."""

from datetime import date, datetime
from decimal import Decimal

import ibis
import numpy as np
import pytest
from ibis import _

import sverify as sv
from sverify.conditions import _positions


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
@pytest.mark.parametrize("name", ["rel", "abs"])
def test_approx_refuses_a_non_finite_tolerance(name, bad):
    with pytest.raises(ValueError, match="finite"):
        sv.approx(ibis._.x <= 1, **{name: bad})


def test_a_tolerance_is_named_in_approx_and_within():
    """#4948: a bare number meant relative in `approx` and absolute in
    `within`, so both take each tolerance by name only."""
    with pytest.raises(TypeError):
        sv.approx(ibis._.x <= 100, 0.01)  # type: ignore[misc]
    with pytest.raises(TypeError):
        sv.within(0.01)  # type: ignore[misc]
    assert sv.approx(ibis._.x <= 100, rel=0.01).rel == 0.01
    assert sv.within(abs=0.01).abs == 0.01


def test_approx_refuses_a_non_finite_ulps():
    with pytest.raises(ValueError, match="finite"):
        sv.approx(ibis._.x <= 1, ulps=float("inf"))  # type: ignore[arg-type]


@pytest.mark.parametrize("to", ["ab", ("a", "b", "c"), ("a",), 5])
def test_references_refuses_a_malformed_target(to):
    with pytest.raises(TypeError, match="to="):
        sv.references("x", to=to)


def test_references_still_takes_the_documented_forms():
    assert sv.references("x", to=("c", "id")).others == ("id",)
    assert sv.references("x", "y", to=("c", ["a", "b"])).others == ("a", "b")


@pytest.mark.parametrize(
    ("cond", "name"),
    [
        (sv.unique("zz"), "unique"),
        (sv.rows_per("zz", at_most=1), "rows_per"),
        (sv.references("zz", to=("c", "id")), "references"),
    ],
)
def test_an_unknown_column_names_its_condition(cond, name):
    with pytest.raises(ValueError, match=name + r"\(\) names unknown columns"):
        cond._plan_entry("t", lambda t: ["a", "id"])


def test_positions_names_what_it_is_asked():
    with pytest.raises(ValueError, match=r"foo\(\) names unknown columns"):
        _positions(["z"], ["a"], "foo")


D = Decimal
BIG = 2**53 + 1


@pytest.mark.parametrize(
    ("column", "cond", "holds", "proved"),
    [
        # A zero tolerance keeps the bound: `2⁵³ + 1` as a double is `2⁵³`.
        ("decimal(38, 0)", sv.approx(_.h >= BIG, abs=0.0), _.h >= BIG - 1, False),
        ("decimal(38, 0)", sv.approx(_.h >= BIG, rel=0.0), _.h >= BIG, True),
        ("decimal(38, 2)", sv.approx(_.h >= 10**17 + 1, rel=1e-18), _.h >= 10**17, False),
        ("int64", sv.approx(_.h >= BIG, abs=0.0), _.h >= BIG - 1, False),
        # A `Decimal` bound, and a tolerance as it is written (0.29 is 29/100).
        ("decimal(12, 2)", sv.approx(_.h >= D("1.10"), abs=0.01), _.h >= D("1.09"), True),
        ("decimal(12, 2)", sv.approx(_.h >= D("1.10"), abs=0.01), _.h >= D("1.08"), False),
        ("decimal(12, 2)", sv.approx(_.h >= 100, abs=0.29), _.h >= D("99.71"), True),
        ("decimal(12, 2)", sv.approx(_.h >= 100, abs=0.29), _.h >= D("99.70"), False),
        ("decimal(12, 2)", sv.approx(_.h < D("5.00"), abs=0.0), _.h <= D("4.99"), True),
        ("decimal(12, 2)", sv.approx(_.h < D("5.00"), abs=0.0), _.h <= D("5.00"), False),
        (
            "decimal(12, 2)",
            sv.approx(_.h == D("2.00"), abs=0.01),
            _.h.between(D("1.99"), D("2.01")),
            True,
        ),
        (
            "decimal(12, 2)",
            sv.approx(_.h.between(D("0.10"), D("0.30")), abs=0.05),
            _.h.between(D("0.05"), D("0.35")),
            True,
        ),
        ("float64", sv.approx(_.h >= D("1.5"), abs=0.1), _.h >= 1.45, True),
        # So does an integer beside a double written without an exponent (#4352, M16).
        ("int64", sv.approx(_.h >= float(BIG + 1), abs=1.0), _.h >= BIG - 1, False),
        ("int64", sv.approx(_.h >= float(BIG + 1), abs=1.0), _.h >= BIG, True),
        ("int64", sv.approx(_.h <= -float(BIG + 1), abs=1.0), _.h <= -BIG + 1, False),
        ("int64", sv.approx(_.h <= -float(BIG + 1), abs=1.0), _.h <= -BIG, True),
        ("int64", sv.approx(_.h.between(BIG, 1e18), abs=0.0), _.h == BIG - 1, False),
        # The edge is what a double can't hold: the tolerance can be any size.
        ("int64", sv.approx(_.h >= float(BIG + 3), abs=3.0), _.h >= BIG - 1, False),
        ("int64", sv.approx(_.h >= float(BIG + 3), abs=3.0), _.h >= BIG, True),
        ("decimal(38, 0)", sv.approx(_.h >= float(BIG + 3), abs=3.0), _.h >= BIG - 1, False),
        ("decimal(38, 0)", sv.approx(_.h >= float(BIG + 3), abs=3.0), _.h >= BIG, True),
        # A decimal compares with a double exactly, as it is written.
        ("decimal(12, 2)", sv.approx(_.h >= 1.1, abs=0.0), _.h >= D("1.10"), True),
        ("decimal(38, 0)", sv.approx(_.h >= float(BIG + 3), abs=1.0), _.h >= BIG + 1, False),
        ("decimal(38, 0)", sv.approx(_.h >= float(BIG + 3), abs=1.0), _.h >= BIG + 2, True),
        ("decimal(38, 0)", sv.approx(_.h.between(BIG, 1e18), abs=0.0), _.h == BIG - 1, False),
    ],
)
def test_approx_bounds_a_decimal_exactly(column, cond, holds, proved):
    """The relaxed bound of an integer or a decimal is computed exactly: in
    doubles it rounded to a weaker one, and `approx` was proved of a value
    past its tolerance; a `Decimal` bound raised (#5144)."""
    t = ibis.table({"h": column}, name="t")
    report = sv.verify(t.select("h"), requires={"t": [holds]}, ensures=[cond], counterexamples=0)
    assert (report.verdict == sv.Verdict.PROVED) is proved


def test_approx_writes_a_bound_no_weaker_than_the_tolerance():
    """Without the checker: a bound on the column's own scale carries its type
    (Ibis writes a bare `Decimal` as a DECIMAL(18, 3)), a finer one is a double
    where that writes it exactly, and any other moves inward."""
    t = ibis.table({"h": "decimal(12, 2)", "i": "int64"}, name="t")

    def bound(cond):
        right = cond(t).op().right
        return right.value, right.dtype

    assert bound(sv.approx(_.h >= D("1.10"), abs=0.01)) == (D("1.09"), ibis.dtype("decimal(3, 2)"))
    assert bound(sv.approx(_.h >= 100, abs=0.29))[0] == D("99.71")
    assert bound(sv.approx(_.h <= 100))[0] == 100.0001  # an average has more places than Ibis gives
    fine = D("0.00000000000000000001")
    assert bound(sv.approx(_.h >= 1 + fine, abs=0.0))[0] == D("1.01")
    assert bound(sv.approx(_.i <= BIG, abs=0.0))[0] == BIG
    assert bound(sv.approx(_.i >= float(BIG + 1), abs=1.0))[0] == BIG
    assert bound(sv.approx(_.i <= -float(BIG + 1), abs=1.0))[0] == -BIG
    assert bound(sv.approx(_.h >= 100, abs=np.float64(0.29)))[0] == D("99.71")
    assert bound(sv.approx(_.i < 10, abs=0.5))[0] == 10
    assert bound(sv.approx(_.i < 10, abs=0.0))[0] == 9


@pytest.mark.parametrize(
    ("column", "cond"),
    [
        ("date", _.h >= date(2024, 1, 1)),
        ("timestamp", _.h >= datetime(2024, 1, 1)),
        ("boolean", _.h == True),  # noqa: E712
    ],
)
def test_approx_moves_only_a_number(column, cond):
    """A date, a timestamp or a Boolean has no tolerance here: it is refused,
    never moved through a double."""
    with pytest.raises(TypeError, match="relaxes comparisons of a column with a number"):
        sv.approx(cond, abs=1.0)(ibis.table({"h": column}, name="t"))
