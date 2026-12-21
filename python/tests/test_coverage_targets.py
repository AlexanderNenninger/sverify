"""The 1.0 coverage targets (#743): each target's probes give what
`sverify_dev.coverage_targets` records, and the list is well formed and in
`docs/coverage-targets.md`."""

import re
from pathlib import Path

import pytest

from _repo import needs_repo
from sverify_dev.coverage import CASES
from sverify_dev.coverage_targets import AREAS, TARGETS, Target, probe, report

DOC = Path(__file__).resolve().parents[2] / "docs" / "coverage-targets.md"


@pytest.mark.parametrize("t", TARGETS, ids=lambda t: f"{t.area}: {t.name}")
def test_target_is_as_recorded(t: Target):
    refusals = probe(t)
    if t.covered:
        assert not refusals, refusals
    else:
        assert refusals, "covered now: set covered=True in its area's file"


def test_targets_are_well_formed():
    names = [t.name for t in TARGETS]
    assert len(names) == len(set(names))
    labels = {c.label for c in CASES}
    for t in TARGETS:
        assert t.area == next(m.AREA for m in AREAS if t in m.TARGETS)
        assert t.sql or t.ibis, t.name
        assert t.ibis is None or t.ibis in labels, t.ibis
        if not t.covered:
            # What is left says where it is tracked, or why it is left.
            assert t.issue or t.why, t.name
        if t.decision == "skipped":
            assert t.why, t.name


@needs_repo
def test_doc_lists_every_target():
    doc = DOC.read_text()
    missing = [t.name for t in TARGETS if t.name not in doc]
    assert not missing, missing


@needs_repo
def test_doc_gives_what_the_targets_record():
    """The doc's `Today` column and the count of each area follow `covered`."""
    rows = {}
    counts = {}
    area = ""
    for line in DOC.read_text().splitlines():
        if line.startswith("### "):
            area = line[4:].lower()
        elif m := re.fullmatch(r"(\d+) of (\d+) in for 1.0 covered\.", line):
            counts[area] = (int(m[1]), int(m[2]))
        elif line.startswith("| ") and line.count("|") >= 6:
            cells = [c.strip() for c in line.strip("|").split("|")]
            rows[cells[0]] = cells[2]
    wrong = [t.name for t in TARGETS if rows[t.name] != ("covered" if t.covered else "—")]
    assert not wrong, f"the doc's Today column differs from `covered`: {wrong}"
    for m in AREAS:
        ins = [t for t in TARGETS if t.area == m.AREA and t.decision == "in"]
        assert counts[m.AREA] == (sum(t.covered for t in ins), len(ins)), m.AREA


def test_report_counts_in_targets():
    probed = {t.name: [] if t.covered else ["refused"] for t in TARGETS}
    ins = [t for t in TARGETS if t.decision == "in"]
    done = sum(t.covered for t in ins)
    assert report(probed).startswith(f"{done} of {len(ins)} constructs in for 1.0 are covered")
