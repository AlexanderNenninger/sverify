"""The checker-speed guard's verdict (`python/scripts/lean/checker_speed.py`)."""

import gzip
import importlib.util
import json

import pytest

from _repo import ROOT, needs_repo

pytestmark = needs_repo


@pytest.fixture(scope="module")
def speed():
    spec = importlib.util.spec_from_file_location(
        "checker_speed", ROOT / "python" / "scripts" / "lean" / "checker_speed.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _row(name, base_ms, head_ms):
    return {
        "id": name,
        "flags": ["--contract"],
        "base": base_ms / 1000,
        "head": head_ms / 1000,
        "base_answer": "0:a",
        "head_answer": "0:a",
    }


def test_noise_passes(speed):
    warnings, _ = speed.verdict(
        [_row("q1", 100, 105), _row("q2", 50, 48), _row("q3", 2, 9)], 1.3, 1.1, 5.0
    )
    assert warnings == []  # q3 is under 5 ms on the base: its ratio isn't judged


def test_a_slow_request_is_named(speed):
    warnings, lines = speed.verdict([_row("q1", 100, 101), _row("q27", 98, 552)], 1.3, 1.1, 5.0)
    assert any(w.startswith("q27 --contract: 5.63x") for w in warnings)
    assert set(warnings) <= set(lines)


def test_a_slow_set_is_named(speed):
    warnings, _ = speed.verdict([_row(f"q{i}", 100, 115) for i in range(5)], 1.3, 1.1, 5.0)
    assert warnings == ["The set takes 1.15x as long, over 1.1x."]


def test_the_requests_file_reads(speed):
    reqs = speed.load(speed.REQUESTS)
    assert reqs and all({"id", "flags", "stdin"} <= r.keys() for r in reqs)
    with gzip.open(speed.REQUESTS, "rt") as f:
        assert json.loads(f.readline())["stdin"]
