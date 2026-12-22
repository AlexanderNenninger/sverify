"""Conditions refuse the arguments they cannot honour when they are built
(#4502 Z82, Z85, Z86)."""

import ibis
import pytest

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
