"""The ledger core the engine replays share (#3382): the outcomes' order, the
gate's rule, the comparison with stored ledgers and the summary table."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from sverify_dev import replay_ledger as rl


def test_every_replay_lists_its_outcomes_in_one_order() -> None:
    assert rl.outcomes() == ("agree", "disagree", "refused", "skipped")
    assert rl.outcomes("unproved") == ("agree", "disagree", "refused", "unproved", "skipped")
    assert rl.outcomes("unattributed", "unproved") == rl.OUTCOMES
    assert sorted(rl.OUTCOMES, key=rl.RANK.__getitem__)[0] == "disagree"
    assert max(rl.RANK, key=rl.RANK.__getitem__) == "skipped"


@pytest.mark.parametrize(
    ("was", "now", "fails"),
    [
        ("agree", "refused", True),
        (None, "disagree", True),
        ("refused", "disagree", True),
        ("refused", "agree", False),
        ("skipped", "refused", False),
        (None, "agree", False),
    ],
)
def test_the_gate_fails_on_a_new_disagreement_or_a_lost_agreement(
    was: str | None, now: str, fails: bool
) -> None:
    assert rl.fails(was, now) is fails


@pytest.mark.parametrize(
    ("was", "now", "fails"),
    [
        (rl.ENGINE_REFUSED, "refused", True),
        (rl.ENGINE_REFUSED, "skipped", True),
        (rl.ENGINE_REFUSED, rl.GONE, True),
        (rl.ENGINE_REFUSED, "disagree", True),
        (rl.ENGINE_REFUSED, rl.ENGINE_REFUSED, False),
        (rl.ENGINE_REFUSED, "agree", False),
        ("agree", rl.ENGINE_REFUSED, True),
        ("agree", rl.GONE, True),
        ("refused", rl.GONE, False),
        (None, rl.ENGINE_REFUSED, False),
    ],
)
def test_an_engine_refused_agreement_is_an_agreement_for_the_gate(
    was: str | None, now: str, fails: bool
) -> None:
    assert rl.fails(was, now) is fails


def test_a_reason_drops_object_addresses() -> None:
    """A Python object's repr names its address, which differs on every run, so
    a recorded reason would churn at each re-record (#3974)."""
    reason = "translator: Aggregate(<ibis.relations.DatabaseTable object at 0x7c2e2836b110>, {})"
    again = reason.replace("0x7c2e2836b110", "0x7501bc0b63f0")
    assert rl.normalize(reason) == rl.normalize(again)
    assert rl.normalize(reason) == (
        "translator: Aggregate(<ibis.relations.DatabaseTable object>, {})"
    )


def test_changes_compare_with_the_stored_ledgers(tmp_path: Path) -> None:
    stored = {"results": {"a": {"outcome": "agree"}, "b": {"outcome": "refused"}}}
    (tmp_path / "m.json").write_text(json.dumps(stored))
    fresh = {
        "m": {
            "results": {
                "a": {"outcome": "refused", "construct": "x"},
                "b": {"outcome": "agree"},
                "c": {"outcome": "unattributed", "reason": "r"},
            }
        }
    }
    failed, notes, better = rl.changes(
        fresh,
        tmp_path,
        entries=lambda led: led["results"],
        name=lambda m, t: f"{m}::{t}",
        finding=lambda r: "untriaged" if r["outcome"] == "unattributed" else None,
    )
    assert failed == ["m::a: agree -> refused (x)", "m::c: None -> unattributed (r) [untriaged]"]
    assert notes == better == ["m::b: refused -> agree ()"]


def test_changes_fail_on_a_stored_agreement_the_replay_lost(tmp_path: Path) -> None:
    stored = {"results": {"a": {"outcome": "agree"}, "b": {"outcome": "refused"}}}
    (tmp_path / "m.json").write_text(json.dumps(stored))
    failed, notes, better = rl.changes(
        {"m": {"results": {}}},
        tmp_path,
        entries=lambda led: led["results"],
        name=lambda m, t: f"{m}::{t}",
    )
    assert failed == ["m::a: agree -> gone"]
    assert notes == ["m::b: refused -> gone"]
    assert better == []


def test_an_agreement_that_is_not_stored_is_a_warning(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nothing guards it until the ledgers hold it (#6949)."""
    assert rl.gained("refused", "agree") and rl.gained(None, rl.ENGINE_REFUSED)
    assert rl.gained(rl.ENGINE_REFUSED, "agree")
    assert not rl.gained("agree", "agree") and not rl.gained("agree", rl.ENGINE_REFUSED)
    assert not rl.gained("refused", "unproved")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    rl.warn_unstored([], "x")
    assert capsys.readouterr().out == ""
    rl.warn_unstored(["m::b: refused -> agree ()"], rl.regen("polars-ledgers"))
    first, line = capsys.readouterr().out.splitlines()
    assert first.startswith("::warning title=Replay ledgers are behind::1 agreement is not")
    assert first.endswith("-f task=polars-ledgers")
    assert line == "  m::b: refused -> agree ()"


def test_a_pytest_run_that_does_not_exit_0_or_1_ends_the_replay(tmp_path: Path) -> None:
    out = tmp_path / "out.jsonl"
    out.write_text('{"test": "t"}\n')
    ok = [sys.executable, "-c", "raise SystemExit(1)"]
    assert rl.run_pytest([(ok, None)], tmp_path, {}, out) == [{"test": "t"}]
    crash = [sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"]
    with pytest.raises(SystemExit, match="partial"):
        rl.run_pytest([(crash, None)], tmp_path, {}, out)


def test_a_test_takes_its_worst_case() -> None:
    cases = [{"outcome": "agree"}, {"outcome": "refused", "construct": "x"}]
    assert rl.worst([*cases, {"outcome": "skipped", "reason": "r"}], "none")["outcome"] == "refused"
    skipped = [{"outcome": "skipped", "reason": "b"}, {"outcome": "skipped", "reason": "a"}]
    assert rl.worst(skipped, "none") == {"outcome": "skipped", "reason": "a"}
    assert rl.worst([], "none") == {"outcome": "skipped", "reason": "none"}


def test_the_summary_table_has_a_column_per_outcome() -> None:
    assert rl.table(("agree", "skipped"), "File", ["Refused by"]) == [
        "| File | Agree | Skipped | Refused by |",
        "|---|---:|---:|---|",
    ]


def test_a_replay_pins_the_zone_to_utc(monkeypatch):
    """The ledgers are recorded in UTC: `pin_utc` makes a machine in another zone read
    `TIMESTAMPTZ` values as CI does, and a test that covers a zone sets its own."""
    import time

    import duckdb

    def zone() -> str:
        return duckdb.connect().sql("SELECT current_setting('TimeZone')").fetchall()[0][0]

    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    try:
        assert zone() == "Europe/Berlin"
        rl.pin_utc()
        assert zone() == "UTC"
    finally:
        monkeypatch.undo()
        time.tzset()
