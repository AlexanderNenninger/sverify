"""The chaos suite: crash injection into pipeline execution (`poe
test-chaos`). Every test here is marked `chaos`, which a run selects only
when its `-m` names it (`tests/_suite.py`), so `poe test`, `poe test-all`
and CI leave the suite out, except for the few short tests marked `in_ci`.

A test that fails appends one record to the run's ledger as soon as it
finishes (`sverify_dev.chaos`): the fault, the setup (from the `scenario`
fixture), the outcome and the invariant. Scenarios that recover write
nothing; the run ends with a count of each, and of how the scripts of the
explorer ended (`scenario["ends"]`). A failure whose signature
`known.json` lists is reported as an expected failure, with its issue; a
new one fails.
"""

from __future__ import annotations

import os
from typing import Any

import pytest

from _ledger import record
from sverify_dev import chaos


def pytest_configure(config: pytest.Config) -> None:
    # The controller names the run; xdist's workers inherit it.
    if not hasattr(config, "workerinput"):
        os.environ.setdefault("SVERIFY_CHAOS_COMMIT", chaos.commit())
        os.environ.setdefault("SVERIFY_CHAOS_RUN", chaos.run_id())
        os.environ.setdefault("SVERIFY_CHAOS_LEDGER", str(chaos.ledger_path()))


def pytest_report_header(config: pytest.Config) -> str | None:
    if "chaos" in (config.option.markexpr or ""):
        return f"chaos ledger: {os.environ.get('SVERIFY_CHAOS_LEDGER')}"
    return None


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        if "chaos" in item.path.parts and not item.get_closest_marker("in_ci"):
            item.add_marker("chaos")


@pytest.fixture
def scenario(request: pytest.FixtureRequest) -> dict[str, Any]:
    """What the test sets up and injects, for its ledger record: `fault`
    (point, when, nth, action) and `setup`."""
    out: dict[str, Any] = {}
    request.node._chaos_scenario = out  # noqa: SLF001
    return out


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo) -> Any:
    outcome = yield
    report = outcome.get_result()
    if call.when != "call" and not (report.failed or report.skipped):
        return
    if call.when == "teardown" or not item.get_closest_marker("chaos"):
        return
    scenario = getattr(item, "_chaos_scenario", {})
    ends = scenario.pop("ends", None)
    if not report.failed:
        if ends:  # those of a failed test count its shrinking too
            lines = (f"\n  {n:6} {end}" for end, n in sorted(ends.items()))
            report.user_properties.append((_ENDS, "".join(lines)))
        return
    rec = record(item, call, scenario)
    chaos.append(chaos.ledger_path(), rec)
    if rec["known"] is not None:
        report.outcome = "skipped"
        report.wasxfail = f"#{rec['known']}: {chaos.signature(rec)}"


_COUNTS = "chaos_counts"
_ENDS = "chaos_ends"
_LINES: list[str] = []


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    # Runs in the controller too, on the workers' reports.
    if "chaos" not in report.keywords:
        return
    counts = _counts()
    for name, ends in report.user_properties:
        if name == _ENDS:
            _LINES.append(f"{report.nodeid}: how its scripts and their refreshes ended{ends}")
    if report.when == "call" or (report.when == "setup" and not report.passed):
        if hasattr(report, "wasxfail") or report.failed:
            kind = "known" if hasattr(report, "wasxfail") else "new"
            counts[kind] = counts.get(kind, 0) + 1
        elif report.skipped:
            counts["not reached"] = counts.get("not reached", 0) + 1
        else:
            counts["recovered"] = counts.get("recovered", 0) + 1


def _counts() -> dict[str, int]:
    return _STATE.setdefault(_COUNTS, {})


_STATE: dict[str, dict[str, int]] = {}


def pytest_terminal_summary(terminalreporter: Any) -> None:
    counts = _counts()
    if not counts or hasattr(terminalreporter.config, "workerinput"):
        return
    for line in _LINES:
        terminalreporter.write_line(line)
    ran = counts.get("recovered", 0) + counts.get("known", 0) + counts.get("new", 0)
    terminalreporter.write_line(
        f"chaos: {ran} scenario(s) ran, {counts.get('recovered', 0)} recovered, "
        f"{counts.get('known', 0)} failed with a known signature, "
        f"{counts.get('new', 0)} with a new one; {counts.get('not reached', 0)} not reached. "
        f"Failures: {os.environ.get('SVERIFY_CHAOS_LEDGER')}"
    )
