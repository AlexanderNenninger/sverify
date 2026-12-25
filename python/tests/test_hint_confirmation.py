"""A report's hints are confirmed when one is first read, not in `verify` (#5515).

A hint (`Issue.hint`, `needs`, `suggested_requires`) is advice that a proof
confirms, one proof for each distinct hint, and on a wide table those proofs
were most of the time of `verify`. No verdict, digest or contract reads them,
so they run when the report's text, JSON or `suggested_requires` first does.
"""

import copy
import dataclasses
import os
import pickle
import threading

import ibis
import pytest

import sverify as sv
from sverify import _checker


def _query(prefix: str = ""):
    """Sums of integer columns that may overflow: each one is an issue with a hint. A
    prefix on the column names gives a request the checker has not answered yet."""
    t = ibis.table({prefix + c: "int64" for c in "abcdef"}, name="t")
    a, b, c, d, e, f = (t[prefix + k] for k in "abcdef")
    return t.select(x=a + b, y=c + d, z=e * f)


@pytest.fixture
def requests(monkeypatch):
    """The `--contract` requests the checker gets, as a list."""
    monkeypatch.setenv("SVERIFY_CACHE", "off")
    seen: list[int] = []
    real = _checker._run_checker

    def spy(path, build, flags, stdin, manifests):
        if "--contract" in flags:
            seen.append(len(stdin))
        return real(path, build, flags, stdin, manifests)

    spy.cache_info = real.cache_info  # type: ignore[attr-defined]
    spy.cache_clear = real.cache_clear  # type: ignore[attr-defined]
    monkeypatch.setattr(_checker, "_run_checker", spy)
    return seen


def test_the_verdict_needs_no_confirming_proof(requests):
    report = sv.verify(_query())
    first = len(requests)
    assert str(report.verdict)  # reads no hint
    assert len(requests) == first
    str(report)  # reads them
    assert len(requests) > first


def test_the_proofs_run_once(requests):
    report = sv.verify(_query())
    first = len(requests)
    text, again = str(report), str(report)
    after = len(requests)
    assert text == again
    str(report), report.to_json(), report.suggested_requires
    assert len(requests) == after > first


def test_a_copy_has_the_hints_and_a_report_read_later_has_the_same_text(requests):
    report = sv.verify(_query())
    issue = report.issues[0]
    assert issue._pending is not None  # the proofs have not run
    clone = copy.copy(issue)  # settles the proofs: a pickled issue needs no checker
    assert clone.hint == issue.hint
    assert clone.suggested_requires == issue.suggested_requires
    assert clone._pending is None
    assert str(sv.verify(_query())) == str(report)


def test_the_proofs_use_the_environment_of_verify(requests, monkeypatch, tmp_path):
    expected = str(sv.verify(_query()))
    report = sv.verify(_query())
    monkeypatch.setenv("SVERIFY_CHECKER", str(tmp_path / "no-such-checker"))
    assert str(report) == expected


def test_a_failed_proof_leaves_the_hint_unconfirmed(requests, monkeypatch):
    from sverify import contracts

    report = sv.verify(_query())

    def fail(*args, **kwargs):
        raise RuntimeError("no checker")

    monkeypatch.setattr(contracts, "_verify_once", fail)
    text = str(report)  # prints
    assert all(not i.suggested_requires and not i.needs for i in report.issues)
    assert text


def test_two_threads_confirm_once(requests):
    one = sv.verify(_query())
    before = len(requests)
    str(one)
    single = len(requests) - before
    assert single > 0
    many = sv.verify(_query())
    before = len(requests)
    threads = [threading.Thread(target=lambda: str(many)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(requests) - before == single


def test_a_late_proof_leaves_the_process_environment_alone(requests, monkeypatch):
    class Guarded(dict):
        def __setitem__(self, key, value):
            raise AssertionError(f"wrote {key}")

        def pop(self, *args):
            raise AssertionError("removed a variable")

    report = sv.verify(_query())
    with monkeypatch.context() as m:
        m.setattr(os, "environ", Guarded(os.environ))
        assert str(report)
    assert len(requests) > 1


def test_an_issue_made_with_replace_pickles():
    issue = sv.verify(_query()).issues[0]
    made = dataclasses.replace(issue, hint="a hint", suggested_requires={}, needs=[])
    assert pickle.loads(pickle.dumps(made)).hint == "a hint"


def test_two_threads_with_two_settings_each_read_their_own(monkeypatch):
    monkeypatch.setenv("SVERIFY_CACHE", "off")
    seen: dict[str, set[int]] = {}
    real = _checker._run_checker

    def spy(path, build, flags, stdin, manifests):
        if "--contract" in flags:
            seen.setdefault(threading.current_thread().name, set()).add(_checker.memory_cap_mb())
        return real(path, build, flags, stdin, manifests)

    spy.cache_info = real.cache_info  # type: ignore[attr-defined]
    spy.cache_clear = real.cache_clear  # type: ignore[attr-defined]
    monkeypatch.setattr(_checker, "_run_checker", spy)

    reports = {}
    for cap in ("3000", "5000"):
        monkeypatch.setenv("SVERIFY_CHECKER_MEMORY_MB", cap)
        reports[cap] = sv.verify(_query())
    monkeypatch.setenv("SVERIFY_CHECKER_MEMORY_MB", "4000")
    seen.clear()
    start = threading.Barrier(2)

    def read(cap: str) -> None:
        start.wait()
        str(reports[cap])

    threads = [threading.Thread(target=read, args=(cap,), name=cap) for cap in reports]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert seen == {"3000": {3000}, "5000": {5000}}
    assert os.environ["SVERIFY_CHECKER_MEMORY_MB"] == "4000"


def test_a_copy_made_before_the_hints_were_read_has_the_same_hints():
    report = sv.verify(_query())
    clone = copy.copy(report)
    issue = copy.copy(report.issues[0])  # settles first: the copy carries confirmed hints
    assert str(clone) == str(report)
    assert clone.to_json() == report.to_json()
    assert clone.suggested_requires == report.suggested_requires
    assert issue.hint == report.issues[0].hint
    assert issue.suggested_requires == report.issues[0].suggested_requires


def test_the_watchdog_gets_the_cap_the_report_was_verified_under(monkeypatch):
    monkeypatch.setenv("SVERIFY_CACHE", "off")
    caps: list[int] = []
    real = _checker._run_checker

    def spy(path, build, flags, stdin, manifests):
        out = real(path, build, flags, stdin, manifests)
        if "--contract" in flags:
            caps.append(_checker._CHECKER.cap)
        return out

    spy.cache_info = real.cache_info  # type: ignore[attr-defined]
    spy.cache_clear = real.cache_clear  # type: ignore[attr-defined]
    monkeypatch.setattr(_checker, "_run_checker", spy)
    monkeypatch.setenv("SVERIFY_CHECKER_MEMORY_MB", "9000")
    report = sv.verify(_query("cap9000_"))  # the checker answers a repeated request from memory
    monkeypatch.setenv("SVERIFY_CHECKER_MEMORY_MB", "4096")
    caps.clear()
    str(report)
    assert caps
    assert set(caps) == {9000}
