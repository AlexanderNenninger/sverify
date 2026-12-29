"""The search for decisions on rounded doubles (`sverify_dev.decision_fuzz`)."""

import itertools
import random
from collections import Counter
from types import SimpleNamespace

import pytest

from _default_engine import as_a_user
from sverify.engine import ENGINES
from sverify_dev import decision_fuzz as fuzz

TIE = {
    "class": "ties",
    "engine": "duckdb",
    "data": "apart",
    "inner": "sum",
    "value": "s",
    "decision": "SELECT id FROM z WHERE v > {lit}",
    "order": 1,
}
EDGE = {
    "class": "edges",
    "engine": "duckdb",
    "kind": "domain",
    "expression": "sqrt(a)",
    "data": "mid",
    "promise": "v IS NOT NULL",
}
STEP = {
    "class": "steps",
    "engine": "duckdb",
    "data": "tenths",
    "middle": "s",
    "decision": "v > lit",
    "way": "sums | middle, decision",
    "sink": "none",
    "append": True,
    "order": 1,
}


@pytest.fixture(autouse=True)
def without_a_default_engine(monkeypatch):
    """The night runs the search where both engines are installed and none is the default
    (#5003): each call has to name its own."""
    as_a_user(monkeypatch)


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("case", [TIE, EDGE, STEP], ids=lambda c: c["class"])
def test_each_class_has_a_plan_that_gives_the_references_rows(case, engine):
    assert fuzz.outcome({**case, "engine": engine}) == ("right", "")


def test_a_wrong_sum_is_a_finding(monkeypatch):
    """The naive sum of the first group is a digit above the literal, so its id is kept."""
    monkeypatch.setattr(fuzz, "_refresh", lambda case, tab, lit: ["[0]"])
    kind, detail = fuzz.outcome(STEP)
    assert kind == "wrong rows" and "reference []" in detail


def test_a_class_without_rows_is_a_finding(monkeypatch):
    refuses = (lambda rng: {}, lambda case: ("refused", ""), ())
    monkeypatch.setattr(fuzz, "CLASSES", {"ties": refuses})
    clock = itertools.count()  # 1 s later at each reading: one case on any machine
    monkeypatch.setattr(fuzz, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    found, counts = fuzz.search(2)
    assert [f["oracle"] for f in found] == ["empty"] and counts["ties"]["refused"]


def test_every_drawn_case_is_well_formed():
    rng = random.Random(0)
    for name, (draw, _check, named) in fuzz.CLASSES.items():
        for _ in range(50):
            case = draw(rng)
            assert set(named) <= set(case), name


def test_the_counts_say_what_was_compared():
    right = Counter({"right": 5, "unproved": 3, "wrong rows": 1})
    counts = {"cases": 9, "compared": 6, "broken": 0, "without_rows": []}
    assert fuzz.summed({"ties": right}) == counts
    lost = Counter({"error": 7, "unproved": 2})
    counts = {"cases": 18, "compared": 6, "broken": 7, "without_rows": ["edges"]}
    assert fuzz.summed({"ties": right, "edges": lost}) == counts
