"""The Wheels workflow's nightly: every job that tests the built wheels against
this checkout stamps the nightly's version on it first."""

from __future__ import annotations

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
