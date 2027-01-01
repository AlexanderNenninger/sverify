"""A start of 0 in `substring` (`zero_start`, D83, #6943): position 0 is before the first character
in the portable semantics, on DuckDB and on Polars, and is the first on Spark."""

from __future__ import annotations

import ibis
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED

T = ibis.table({"s": "string", "a": "int64"}, name="t")
RANGE = [_.s.notnull(), _.a.between(-5, 5)]


def verified(start: str, semantics: str, *requires) -> sv.Report:
    """`substring(s, start, 2)` as SQL, whose start counts from 1."""
    return sv.verify(
        sv.sql(f"SELECT substring(s, {start}, 2) AS v FROM t", tables={"t": T}),
        requires={"t": [*RANGE, *requires]},
        ensures=[_.v.notnull()],
        semantics=semantics,
        counterexamples=0,
    )


#: Starts shown not to be 0, by what shows it.
NONZERO = {
    "a constant": ("1", ()),
    "a later constant": ("3", ()),
    "from the end": ("-2", ()),
    "requires": ("a", (_.a >= 1,)),
    "its range": ("a + 6", ()),
}


@pytest.mark.parametrize("name", NONZERO)
@pytest.mark.parametrize("semantics", ["portable", *PROFILED])
def test_a_start_shown_not_to_be_zero_closes_the_option(name: str, semantics: str) -> None:
    """Spark's and Polars's own verdicts stay open for any start: at `substring_range`, and on
    Polars, which counts from 0, at `string_positions`."""
    start, requires = NONZERO[name]
    report = verified(start, semantics, *requires)
    assert report.verdict == sv.Verdict.PROVED, report
    if semantics != "portable":
        assert report.meaning is not None
        assert set(report.meaning.open) <= {"substring_range", "string_positions"}, report.meaning
    if semantics == "spark":
        assert report.meaning is not None
        assert report.meaning.bases["zero_start"] == "nonzero start"


@pytest.mark.parametrize("start", ["a", "0"], ids=["may be 0", "is 0"])
@pytest.mark.parametrize("semantics", ["portable", *PROFILED])
def test_a_start_that_may_be_zero_is_open_on_spark_alone(semantics: str, start: str) -> None:
    report = verified(start, semantics)
    assert report.verdict == sv.Verdict.PROVED, report
    if semantics != "portable":
        assert report.meaning is not None
        assert ("zero_start" in report.meaning.open) == (semantics == "spark"), report.meaning
