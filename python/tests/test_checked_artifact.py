"""One checked artifact per request (ruling 482, F2, #4641).

A transform's proof is not cached by the transform: each call builds its
request and asks the checker, whose answers are cached by the bytes sent and
the checker's identity (`sverify._checker.run_checker`). So a call sees the
engines installed and the checker in use now, and each call's report is its
own: evidence one call gathers is not on another's.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import _checker, contracts, routes
from sverify.errors import PreconditionError


def _asks(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The requests a transform sends to the checker from now on."""
    sent: list[str] = []
    real = contracts.run_checker

    def spy(flags: tuple[str, ...], stdin: str) -> tuple[int, str, str]:
        sent.append(stdin)
        return real(flags, stdin)

    monkeypatch.setattr(contracts, "run_checker", spy)
    return sent


def _keep() -> sv.ContractedTransform:
    @sv.transform(requires={"t": [_.a > 0]}, ensures=[_.a > 0])
    def keep(t):
        return t.select("a")

    return keep


T = ibis.table({"a": "int64"}, name="t")


def test_a_call_asks_the_checker_again_after_the_installed_engines_change(monkeypatch):
    """The request names the engines a route may reach, so a call after one is
    installed asks the checker with the new list, not a proof made without it."""
    keep = _keep()
    keep(T)
    sent = _asks(monkeypatch)
    engines = sorted({*routes.translations(), "acme"})
    monkeypatch.setattr(routes, "translations", lambda: engines)
    keep(T)
    assert any('"acme"' in s for s in sent)


def test_a_call_asks_the_checker_again_after_the_checker_changes(monkeypatch, tmp_path):
    """Another checker binary answers for itself: a call after `SVERIFY_CHECKER`
    names it asks it, not the proof the first checker gave."""
    keep = _keep()
    keep(T)
    other = tmp_path / "substrait-check"
    other.symlink_to(Path(_checker.checker_path()).resolve())
    monkeypatch.setenv("SVERIFY_CHECKER", os.fspath(other))
    sent = _asks(monkeypatch)
    keep(T)
    assert sent
    assert keep.report is not None and keep.report._checker.get("source") == "env"


def test_a_call_with_nothing_changed_starts_no_checker_process(monkeypatch):
    """The saving the transform's own cache gave: a call again with the same
    request is answered from the checker's cache, without a process."""
    keep = _keep()
    keep(T)
    asked: list[tuple[str, ...]] = []
    real = _checker._CHECKER.ask

    def ask(
        flags: tuple[str, ...], stdin: str, manifests: tuple[Any, ...] = ()
    ) -> tuple[int, str, str]:
        asked.append(flags)
        return real(flags, stdin, manifests)

    monkeypatch.setattr(_checker._CHECKER, "ask", ask)
    keep(T)
    assert asked == []


def test_each_call_has_its_own_report():
    """Two calls give two reports, and what a run adds to one (its route, its
    gate) is not on the other."""
    keep = _keep()
    con = sv.connect("duckdb")
    con.put("t", pa.table({"a": pa.array([1, 2], pa.int64())}))
    keep(con.table("t"))
    first = keep.report
    keep(con.table("t"))
    second = keep.report
    assert first is not None and second is not None and first is not second
    first.run(con)
    assert first.routes and not second.routes


def test_a_function_condition_is_read_once_per_call():
    """Ruling 482's test for F1 and F2, which #4437 made pass: a counting
    condition that alternates is called once per call, and the proof and the
    check on the data both read that one value."""
    calls = {"n": 0}

    def alternating(t):
        calls["n"] += 1
        # Odd calls state a > 0, which every row meets; even calls a > 100.
        return t.a > 0 if calls["n"] % 2 else t.a > 100

    @sv.transform(requires={"t": [alternating]}, ensures=[_.a > 0])
    def keep(t):
        return t.select("a")

    con = sv.connect("duckdb")
    con.put("t", pa.table({"a": pa.array([5], pa.int64())}))
    keep(con.table("t"))
    assert calls["n"] == 1
    with pytest.raises(PreconditionError, match=r"1 row\(s\) of t violate alternating"):
        keep(con.table("t"))
    assert calls["n"] == 2
    keep(con.table("t"))
    assert calls["n"] == 3
