"""The ledgers of the replay of Ibis's own backend tests (#860,
`sverify_dev.ibis_replay`).

The replay itself needs Ibis's sources and test data, which CI's `evidence`
job fetches; these tests read the ledgers it writes."""

from __future__ import annotations

import json
import re

import pytest

from _repo import needs_repo
from sverify_dev import ibis_replay as replay

pytestmark = needs_repo


@pytest.fixture(scope="module")
def ledgers() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text()) for p in sorted(replay.LEDGERS.glob("test_*.json"))}


def test_one_ledger_per_module(ledgers) -> None:
    assert set(ledgers) == set(replay.MODULES)
    for module, led in ledgers.items():
        assert led["module"] == module
        assert led["ibis"] == replay.IBIS_TAG
        assert led["license"] == "Apache-2.0"
    assert (replay.LEDGERS / "LICENSE-ibis").read_text().strip().startswith("Apache License")


def test_ibis_is_the_release_the_lock_pins() -> None:
    lock = (replay.ROOT / "uv.lock").read_text()
    m = re.search(r'name = "ibis-framework"\nversion = "([^"]+)"', lock)
    assert m and m[1] == replay.IBIS_TAG


def test_summaries_count_the_results(ledgers) -> None:
    for led in ledgers.values():
        counts = {k: 0 for k in replay.OUTCOMES}
        for r in led["results"].values():
            counts[r["outcome"]] += 1
        assert led["summary"] == counts


def test_no_disagreement_without_an_issue(ledgers) -> None:
    """A proved expression that gives other rows than Ibis's is a soundness
    question: it is fixed, or its entry names the issue."""
    for module, led in ledgers.items():
        for test, r in led["results"].items():
            if r["outcome"] == "disagree":
                assert r.get("issue"), f"{module}::{test}: {r['reason']}"


def test_every_refusal_waits_on_an_issue_or_is_by_design(ledgers) -> None:
    for module, led in ledgers.items():
        for test, r in led["results"].items():
            if r["outcome"] == "refused":
                assert r.get("issue") or r.get("design"), f"{module}::{test}: {r['construct']}"


def test_every_construct_entry_is_used(ledgers) -> None:
    """`constructs.json` lists only what the ledgers meet."""
    refused = [
        r["construct"]
        for led in ledgers.values()
        for r in led["results"].values()
        if r["outcome"] == "refused"
    ]
    for c in json.loads(replay.CONSTRUCTS.read_text())["constructs"]:
        assert any(c["match"] in x for x in refused), c["match"]
        assert ("issue" in c) != ("design" in c), c


def test_write_keeps_a_stored_issue_or_design(tmp_path, monkeypatch) -> None:
    """A re-recorded entry with the same outcome keeps the `issue` or
    `design` written by hand, where its refusal's text names neither (#4828)."""
    stored = {
        "a": {"outcome": "refused", "construct": "x is not supported", "issue": 7},
        "b": {"outcome": "refused", "construct": "y is not supported", "design": "by design"},
        "c": {"outcome": "disagree", "reason": "rows differ", "issue": 8},
        "d": {"outcome": "refused", "construct": "z is not supported", "issue": 9},
    }
    (tmp_path / "test_m.json").write_text(json.dumps({"results": stored}))
    monkeypatch.setattr(replay, "LEDGERS", tmp_path)
    monkeypatch.setattr(replay, "waits_on", lambda construct: {})

    def rec(test: str, outcome: dict) -> dict:
        return {"test": f"ibis/test_m.py::{test}", "passed": True, "replays": [outcome]}

    fresh = replay.ledgers(
        [
            rec("a", {"outcome": "refused", "construct": "x is not supported, reworded"}),
            rec("b", {"outcome": "refused", "construct": "y is not supported"}),
            rec("c", {"outcome": "disagree", "reason": "rows differ"}),
            rec("d", {"outcome": "agree"}),
        ]
    )["test_m"]["results"]
    assert fresh["a"]["issue"] == 7
    assert fresh["b"]["design"] == "by design"
    assert fresh["c"]["issue"] == 8
    assert "issue" not in fresh["d"]  # the outcome moved: the old reason no longer applies


def test_normalize_keeps_the_issue_and_drops_the_numbers() -> None:
    assert replay.normalize("lambdas have no SQL form yet (#1234), 12 rows") == (
        "lambdas have no SQL form yet (#1234), N rows"
    )


def test_rows_compare_as_multisets_with_doubles_to_twelve_digits() -> None:
    import pyarrow as pa

    a = pa.table({"x": [1.0, 0.1 + 0.2, float("nan")], "s": ["a", "b", None]})
    b = pa.table({"x": [0.3, float("nan"), 1.0], "s": ["b", None, "a"]})
    assert replay.same(a, b) is None
    assert replay.same(a, b.slice(0, 2)) == "3 rows, Ibis 2"
