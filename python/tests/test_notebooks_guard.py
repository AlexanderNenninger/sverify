"""`scripts/release/notebooks_guard.py`: an older release never replaces newer notebooks,
and a version that doesn't compare stops the publisher (#4258, #6099)."""

from __future__ import annotations

import importlib.util

import pytest
from packaging.version import InvalidVersion

from _repo import ROOT, needs_repo

pytestmark = needs_repo

SCRIPT = ROOT / "python" / "scripts" / "release" / "notebooks_guard.py"


@pytest.fixture(scope="module")
def guard():
    spec = importlib.util.spec_from_file_location("notebooks_guard", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_newer_published_release_stays(guard):
    assert guard.verdict("0.13.0", "0.12.3") == "newer"
    assert guard.verdict("0.12.1", "0.12.2") == "older"
    assert guard.verdict("0.13.0.dev0", "0.12.2") == "newer"


def test_a_version_that_does_not_compare_is_an_error(guard):
    with pytest.raises(InvalidVersion):
        guard.verdict("not a version", "0.12.2")
