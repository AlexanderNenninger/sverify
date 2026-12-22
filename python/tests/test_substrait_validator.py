"""The ledger of `substrait-validator` over every plan `to_substrait` exports
(#862, `sverify_dev.substrait_validator`).

The validator runs in an interpreter of its own (its Substrait bindings
cannot share a process with sverify's), which CI's `evidence` job builds;
these tests read the ledger it writes, and compare a fresh run with it where
`SUBSTRAIT_VALIDATOR_PYTHON` names that interpreter."""

from __future__ import annotations

import collections
import json
import os
import re

import pytest

from _repo import needs_repo
from sverify_dev import substrait_validator as gate

pytestmark = needs_repo

ROOT = gate.ROOT
OUTCOMES = {"agree", "disagree", "refused", "skipped"}


@pytest.fixture(scope="module")
def ledger() -> dict:
    return json.loads(gate.LEDGER.read_text())


def test_summary_counts_the_results(ledger) -> None:
    counts = collections.Counter(r["outcome"] for r in ledger["results"].values())
    assert set(counts) <= OUTCOMES
    assert ledger["summary"] == dict(sorted(counts.items()))


def test_every_disagreement_is_a_listed_finding(ledger) -> None:
    for key, r in ledger["results"].items():
        if r["outcome"] == "disagree":
            assert r["findings"], key
            assert set(r["findings"]) <= set(ledger["findings"]), key
        else:
            assert "findings" not in r, key


def test_every_finding_names_its_record(ledger) -> None:
    """A finding is the validator's or the spec's (an `ST-n` record of
    `docs/upstream/bugs/`) or sverify's (an issue of the fix)."""
    for f, e in ledger["findings"].items():
        record = e["record"]
        assert record, f"finding without a record: {f}"
        if m := re.fullmatch(r"ST-\d+", record):
            assert (ROOT / "docs" / "upstream" / "bugs" / f"{m[0]}.json").exists(), record
        else:
            assert re.fullmatch(r"#\d+", record), record


def test_the_validator_and_the_version_are_pinned(ledger) -> None:
    from sverify.substrait_export import SUBSTRAIT_VERSION

    assert ledger["validator"]["commit"] == gate.COMMIT
    assert ledger["sverify_substrait"] == ".".join(map(str, SUBSTRAIT_VERSION))


def test_normalize_keeps_the_cause_and_drops_the_plan() -> None:
    a = gate.normalize("no impl of lag takes (precision_timestamp<6>, i64)")
    b = gate.normalize("no impl of lag takes (precision_timestamp<9>, i64)")
    assert a == b and "lag" in a


@pytest.mark.slow
@pytest.mark.skipif(
    not os.environ.get("SUBSTRAIT_VALIDATOR_PYTHON"),
    reason="needs substrait-validator's interpreter (CI's evidence job builds it)",
)
def test_a_fresh_run_matches_the_ledger(ledger) -> None:
    fresh = gate.ledger(os.environ["SUBSTRAIT_VALIDATOR_PYTHON"])
    assert gate.problems(fresh, ledger)[0] == []


def test_drift_prints_and_a_lost_validation_fails(ledger) -> None:
    import copy

    fresh = copy.deepcopy(ledger)
    agreed = next(k for k, r in ledger["results"].items() if r["outcome"] == "agree")
    refused = next(k for k, r in ledger["results"].items() if r["outcome"] == "refused")
    fresh["results"][refused] = {"outcome": "agree"}
    fresh["results"]["coverage/new/case [apply]"] = {"outcome": "agree"}
    assert gate.problems(fresh, ledger)[0] == []
    f = next(iter(ledger["findings"]))
    fresh["results"][agreed] = {"outcome": "disagree", "findings": [f]}
    assert gate.problems(fresh, ledger)[0] == [f"{agreed}: validated, now disagree"]


def test_out_writes_the_fresh_ledger_and_check_reads_the_committed_one(
    ledger, tmp_path, monkeypatch
) -> None:
    """`--check --out`, as CI's `evidence` job runs it: the fresh ledger goes
    to `--out` for a commit, and the check compares with the committed one,
    which stays as it is."""
    import copy

    fresh = copy.deepcopy(ledger)
    fresh["results"]["coverage/new/case [apply]"] = {"outcome": "agree"}
    monkeypatch.setattr(gate, "ledger", lambda python, only: fresh)
    before = gate.LEDGER.read_text(encoding="utf-8")
    out = tmp_path / "substrait_validator.json"
    assert gate.main(["--python", "unused", "--check", "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8")) == fresh
    assert gate.LEDGER.read_text(encoding="utf-8") == before


def _stored(**outcomes: str) -> dict:
    return {"findings": {}, "results": {k: {"outcome": v} for k, v in outcomes.items()}}


@pytest.mark.parametrize("now", ["disagree", "refused", "skipped"])
def test_a_plan_that_validated_and_does_not_now_fails_the_gate(now) -> None:
    fails, notes = gate.problems(_stored(a=now), _stored(a="agree"))
    assert fails == [f"a: validated, now {now}"] and notes == []


def test_a_plan_that_no_longer_builds_fails_the_gate_in_every_mode() -> None:
    """It is recorded once, as skipped, under its bare key, where it was recorded per
    mode (#4360, V15)."""
    stored = _stored(**{"a [apply]": "agree", "a [annotate]": "agree"})
    fails, _ = gate.problems(_stored(a="skipped"), stored)
    assert fails == ["a [annotate]: validated, now skipped", "a [apply]: validated, now skipped"]


def test_a_plan_gone_from_the_catalogue_only_drifts() -> None:
    fails, notes = gate.problems(_stored(), _stored(a="agree"))
    assert fails == [] and notes == ["a: agree -> None"]


def test_write_with_only_is_refused() -> None:
    with pytest.raises(SystemExit):
        gate.main(["--python", "x", "--write", "--only", "a"])
