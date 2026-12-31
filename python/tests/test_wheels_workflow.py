"""The Wheels workflow's nightly: every job that tests the built wheels against
this checkout stamps the nightly's version on it first."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from _repo import needs_repo

yaml = pytest.importorskip("yaml")

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github" / "workflows" / "wheels.yml"
STAMP = 'set_version.py "$VERSION"'


def _jobs() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]


@needs_repo
def test_every_wheel_test_runs_on_a_stamped_checkout():
    """`wheel_tests.sh --wheel` installs Snowflake's package from the checkout,
    which pins `sverify==` its own version: a nightly wheel resolves only beside
    a checkout `set_version.py` moved to the nightly's version (run
    49201130280's `test-pythons`)."""
    testing = {}
    for name, job in _jobs().items():
        steps = job.get("steps", [])
        runs = [step.get("run", "") for step in steps]
        tests = [i for i, run in enumerate(runs) if "wheel_tests.sh --wheel" in run]
        if tests:
            stamps = [i for i, run in enumerate(runs) if STAMP in run]
            testing[name] = bool(stamps) and min(stamps) < min(tests)
            if stamps:
                # The stamp is live: the nightly's version reaches it, and it
                # runs when there is one (`if:`, or a shell test of `$VERSION`).
                step = steps[min(stamps)]
                nightly = "${{ needs.nightly.outputs.version }}"
                gated = (
                    step.get("if") == "needs.nightly.outputs.version"
                    or '[ -n "$VERSION" ]' in step["run"]
                )
                testing[name] &= step.get("env", {}).get("VERSION") == nightly and gated
            needs = job.get("needs", [])
            assert "nightly" in ([needs] if isinstance(needs, str) else needs), name
    assert testing and all(testing.values()), testing


@needs_repo
def test_the_whole_suite_runs_on_one_wheel() -> None:
    """The whole suite runs once, on x86 Linux and the newest Python, in parts that make up
    all of it. The other platforms run the tests that a platform can change."""
    jobs = _jobs()
    (step,) = jobs["test-matrix"]["steps"]
    script = step["run"].split("<<'PY'\n")[1].split("\nPY")[0]
    out = subprocess.run(
        [sys.executable, "-c", script],
        env={**os.environ, "PYTHONS": '["3.14", "3.15", "3.13"]'},
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    rows = [tuple(row.values()) for row in json.loads(out.removeprefix("include="))]
    first_cases = "--fast --one-case -n 4 --dist worksteal"
    assert rows == [
        ("ubuntu-latest", "3.15", "--shard 1/2"),
        ("ubuntu-latest", "3.15", "--shard 2/2"),
        ("ubuntu-latest", "3.13", first_cases),
        ("ubuntu-latest", "3.14", first_cases),
        ("ubuntu-24.04-arm", "3.15", "--platform"),
        ("macos-15", "3.15", "--platform"),
    ]
    runs = [s.get("run", "") for s in jobs["test-pythons"]["steps"]]
    assert sum("${{ matrix.tests }}" in run for run in runs) == 1
    builds = [
        s["run"] for s in jobs["build"]["steps"] if "wheel_tests.sh --wheel" in s.get("run", "")
    ]
    assert [run.rstrip().endswith("--platform") for run in builds] == [True]


@needs_repo
def test_the_modules_a_platform_can_change_exist() -> None:
    """A renamed module would drop out of `PLATFORM` without a word."""
    from _suite import PLATFORM

    assert [p for p in sorted(PLATFORM) if not (REPO / p).is_file()] == []


@needs_repo
def test_the_wheel_tests_give_spark_the_heap_ci_gives_it() -> None:
    """Spark's default 1 GB heap ran out in the nightly's wheel tests (OutOfMemoryError,
    12-21), as it did in CI before `PYSPARK_SUBMIT_ARGS` (#4238): both set one value."""
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    script = (REPO / "python" / "scripts" / "release" / "wheel_tests.sh").read_text(
        encoding="utf-8"
    )
    args = "--driver-memory 2g pyspark-shell"
    assert f"PYSPARK_SUBMIT_ARGS: {args}" in ci
    assert f'PYSPARK_SUBMIT_ARGS="${{PYSPARK_SUBMIT_ARGS:-{args}}}"' in script


@needs_repo
def test_no_workflow_chains_assertions_on_one_line():
    """GitHub runs a step's `run` under `bash -e`, which ends it only on the last
    command of an `&&` list: in `test A && test B` a failing A does not stop the
    step. Each `test` stands on a line of its own (#4360, V39)."""
    chained = [
        f"{path.name}:{n}: {line.strip()}"
        for path in sorted((REPO / ".github" / "workflows").glob("*.yml"))
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if line.lstrip().startswith("test ") and " && test " in line
    ]
    assert not chained, "\n".join(chained)


@needs_repo
def test_the_wheels_snapshot_is_compared_before_any_test() -> None:
    """Ruling 529: with the shipped checker the writers read their templates from the wheel's
    snapshot, so a release gate compares it with that checker's own tables."""
    script = (REPO / "python" / "scripts" / "release" / "wheel_tests.sh").read_text(
        encoding="utf-8"
    )
    gate = script.index("_lean_tables.export(flag)")
    tests = script.index("  pytest -p no:cacheprovider")
    assert script.index("env -u SVERIFY_CHECKER") < gate < tests
