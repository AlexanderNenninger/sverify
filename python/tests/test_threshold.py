"""`sverify.threshold`: a check that lets some rows fail is proved by its
strict condition, and is no precondition (ruling 387, #3196).

Each reader states the tool's measure when no row fails, on a table with rows
and on an empty one, as the tool's own code computes it; the tests below cite
it. sverify-dbt's are in `dbt/tests/test_mapping.py`.
"""

from __future__ import annotations

import textwrap
import warnings

import ibis
import pytest
from ibis import _

import sverify as sv
from sverify import odcs
from sverify.conditions import Threshold, label


def test_a_threshold_met_when_no_row_fails_keeps_its_strict_condition():
    t = sv.threshold("x >= 0", passes=["< 10"])
    assert t == Threshold("x >= 0", ("< 10",))
    assert label(t) == "threshold(x >= 0, < 10)"


@pytest.mark.parametrize(
    ("kw", "where"),
    [
        # Soda's `must_be_not_between: [0, 5]` on a count: 0 is between.
        ({"passes": ["not between 0 and 5"]}, "when every row meets it"),
        ({"passes": ["> 3"]}, "when every row meets it"),
        # dbt's `error_if: "< 5"` fails on a count of 0.
        ({"fails": ["< 5"]}, "when every row meets it"),
        # A share that divides by the row count is NULL (or an error) on an
        # empty table, where no comparison holds.
        ({"passes": ["< 5"], "empty": None}, "on an empty table"),
    ],
)
def test_a_threshold_that_fails_when_no_row_fails_is_refused(kw, where):
    with pytest.raises(ValueError, match=where):
        sv.threshold("x >= 0", **kw)


@pytest.mark.parametrize("rounded", ["<= -1e-400", "== 1e-400", "between 1e-400 and 1"])
def test_a_comparison_that_holds_only_in_doubles_is_refused(rounded):
    """#4475 X34: `-1e-400` is `-0.0` as a double, so a measure of 0 met `<=
    -1e-400`, a check it fails as written. Both readings must agree."""
    with pytest.raises(ValueError, match="when every row meets it"):
        sv.threshold("x >= 0", passes=[rounded])
    sv.threshold("x >= 0", passes=["between -1e-400 and 1e-400"])


@pytest.mark.parametrize("bad", ["about 10", "between 1", ""])
def test_a_comparison_it_cannot_read_is_refused(bad):
    with pytest.raises(ValueError, match="cannot read the comparison"):
        sv.threshold("x >= 0", passes=[bad])
    with pytest.raises(ValueError, match="give the comparisons"):
        sv.threshold("x >= 0")


def test_soda_counts_and_percents_are_0_on_an_empty_table():
    """soda-core v3.5.6, `soda/core/soda/execution/metric/derived_metric.py`:
    `derive_*_percentage` returns 0 unless both the count and the row count
    are truthy (`_is_not_undefined_and_is`), so with no row counted, or no
    row at all, `*_percent` is 0, as `*_count` is."""
    for threshold in ("< 1", "<= 0", "between 0 and 5", "!= 1"):
        sv.threshold("x >= 0", passes=[threshold], none_failing=0, empty=0)


def test_great_expectations_passes_an_empty_column():
    """great_expectations 1.25.0, `great_expectations/expectations/expectation.py`:
    a map expectation is "Vacuously true" when `total_count == 0` or
    `nonnull_count == 0`, and `_mostly_success` compares the share of
    non-NULL rows that pass, 1 when none fails, with `mostly` (at most 1)."""
    for mostly in (0.0, 0.5, 0.95, 1.0):
        sv.threshold("x >= 0", passes=[f">= {mostly}"], none_failing=1, empty=1)


def test_verify_proves_a_threshold_by_its_strict_condition():
    t = ibis.table({"x": "int64"}, name="t")
    report = sv.verify(
        t.filter(_.x >= 0), ensures=[sv.threshold(_.x >= 0, passes=["< 10"])], counterexamples=0
    )
    assert report.verdict == sv.Verdict.PROVED
    report = sv.verify(t, ensures=[sv.threshold(_.x >= 0, passes=["< 10"])], counterexamples=0)
    assert not report.ensures[0].proved


def test_a_threshold_is_no_precondition():
    t = ibis.table({"x": "int64"}, name="t")
    tol = sv.threshold(_.x >= 0, passes=["< 10"])
    for requires in ([tol], {"t": [tol]}):
        with pytest.raises(ValueError, match="no precondition"):
            sv.verify(t, requires=requires, ensures=[_.x >= 0])
    with pytest.raises(TypeError, match="no precondition"):
        sv.transform(requires=[tol])(lambda t: t)
    # Its strict condition is one, and proves it downstream.
    report = sv.verify(t, requires=[_.x >= 0], ensures=[tol], counterexamples=0)
    assert report.verdict == sv.Verdict.PROVED


def test_a_transform_does_not_check_a_threshold_on_the_data():
    tol = sv.threshold(_.x >= 0, passes=["< 10"])
    with pytest.raises(TypeError, match="on_unproved"):
        sv.transform(ensures=[tol], on_unproved="check")(lambda t: t)


CONTRACT = """\
apiVersion: v3.1.0
kind: DataContract
id: t
version: 1.0.0
status: active
schema:
  - name: t
    properties:
      - name: n
        logicalType: integer
        quality:
          - metric: nullValues
            mustBeLessThan: 5
            unit: percent
          - metric: invalidValues
            arguments: {validValues: [1, 2]}
            mustBeLessThan: 10
          - metric: nullValues
            mustNotBeBetween: [0, 5]
    quality:
      - type: sql
        query: SELECT COUNT(*) FROM t WHERE n > 5
        mustBeLessOrEqualTo: 3
      - metric: duplicateValues
        arguments: {properties: [n]}
        mustBeLessThan: 2
"""


def test_odcs_reads_a_threshold_as_its_strict_condition():
    """datacontract-cli v1.2.12 runs these rules as Soda checks with the same
    thresholds (`export/sodacl_check_builder.py`, `to_sodacl_thresholds`), a
    `unit: percent` rule as Soda's count; with no row counted, or no row,
    the count and the percent are 0 (soda-core, as above)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        c = odcs.read(textwrap.dedent(CONTRACT))
    got = {label(x) for x in c.tables["t"]}
    assert got == {
        'threshold(NOT "n" IS NULL, < 5)',
        'threshold(("n" IN (1, 2)) OR "n" IS NULL, < 10)',
        "threshold(NOT COALESCE((n > 5), FALSE), <= 3)",
        "threshold(unique(n), < 2)",
    }
    assert all(isinstance(x, Threshold) for x in c.tables["t"])
    [unread] = c.unread
    assert unread.why.startswith("the check fails when every row meets it")
    # In ensures they are proved from their strict conditions; in requires
    # they are refused.
    t = ibis.table(c.schema(), name="t")
    strict = [x.cond for x in c.tables["t"] if isinstance(x, Threshold)]
    report = sv.verify(
        t.select("n"), requires={"t": strict}, ensures=c.conditions(), counterexamples=0
    )
    assert report.verdict == sv.Verdict.PROVED
    with pytest.raises(ValueError, match="no precondition"):
        sv.verify(t, requires={"t": c.conditions()}, ensures=[])


@pytest.mark.parametrize("bad", ["< 1.2.3", "between 0 and 1e", "!= 1-2"])
def test_a_comparison_that_cannot_be_read_is_refused_for_a_null_measure_too(bad: str) -> None:
    """The operands are read before the NULL test, so `fails=[bad]` with a
    NULL measure no longer passes unread (#4502 Z81)."""
    with pytest.raises(ValueError, match="not a number"):
        sv.threshold("x > 0", fails=[bad], none_failing=None, empty=None)
