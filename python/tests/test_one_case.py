"""`SVERIFY_ONE_CASE`, which CI's `outside-repo` job sets: one case of each test."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from _suite import EVERY_CASE

TESTS = Path(__file__).parent

CONFTEST = """\
import _suite

_suite.EVERY_CASE = {"test_x.py::test_listed": "why"}
pytest_configure = _suite.pytest_configure
"""

CASES = """\
import pytest

slow = pytest.mark.slow

@pytest.mark.parametrize("x", [pytest.param(1, marks=slow), 2, 3])
def test_first_is_slow(x): pass

@pytest.mark.parametrize("x", [1, 2])
def test_listed(x): pass

@pytest.mark.parametrize("x", ["a[b]", "c"])
def test_brackets(x): pass

class TestA:
    def test_plain(self): pass

class TestB:
    def test_plain(self): pass
"""


@pytest.mark.parametrize("one", [True, False])
def test_the_first_case_that_the_marks_keep_runs(tmp_path: Path, one: bool) -> None:
    (tmp_path / "conftest.py").write_text(CONFTEST)
    (tmp_path / "test_x.py").write_text(CASES)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "SVERIFY_ONE"))}
    env["PYTHONPATH"] = os.pathsep.join([str(TESTS), *sys.path])
    if one:
        env["SVERIFY_ONE_CASE"] = "1"
    run = [sys.executable, "-m", "pytest", "-q", "--collect-only", "-m", "not slow", str(tmp_path)]
    done = subprocess.run(run, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    found = [line.split("::", 1)[1] for line in done.stdout.splitlines() if "::" in line]
    first = ["test_first_is_slow[2]", "test_listed[1]", "test_listed[2]", "test_brackets[a[b]]"]
    later = ["test_first_is_slow[3]", "test_brackets[c]"]
    plain = ["TestA::test_plain", "TestB::test_plain"]
    assert sorted(found) == sorted(first + plain + ([] if one else later))


def test_every_case_names_tests_that_exist() -> None:
    for test in EVERY_CASE:
        path, name = test.split("::")
        assert f"def {name}(" in (TESTS.parent / path).read_text(encoding="utf-8"), test
