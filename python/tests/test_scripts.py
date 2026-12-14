"""The manual scripts in `python/scripts` that no test or workflow runs still
import: a rename in `sverify` or `sverify_dev` would otherwise break them
unnoticed. Importing runs no `main()`."""

import importlib.util
import queue
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts" / "bench"
MANUAL = ["bench_optimizations"]

#: The Wheels workflow runs these tests with only `python/tests` copied out.
pytestmark = pytest.mark.skipif(not SCRIPTS.is_dir(), reason="the repository is not here")


@pytest.mark.parametrize("name", MANUAL)
def test_script_imports(name, monkeypatch):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)


def load(name, monkeypatch):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("fmt", ["delta", "iceberg"])
def test_bench_io_runs(fmt, tmp_path, monkeypatch):
    """`bench_io.py` drives pipeline internals (`Sink._attach`, `_commit`):
    run its phases on a small table."""
    pytest.importorskip("deltalake")
    pytest.importorskip("pyiceberg")
    bench = load("bench_io", monkeypatch)
    for view in bench.VIEWS:
        root = tmp_path / view
        root.mkdir()
        bench.setup(fmt, root, 1000)
        out = queue.Queue()
        bench.measure(fmt, view, root, 1000, out)
        phases = [name for name, _, _ in out.get()]
        assert phases == ["start", "read", "full", "sink", "incremental", "merge"]


def test_store_gate_measures_row_d(monkeypatch):
    """`store_gate.py` measures row D as ruling 461 restates it: a protocol A
    case and a fixed change at a tiny size, each in a spawned process, give
    the rows S, D and T (#3821)."""
    pytest.importorskip("deltalake")
    monkeypatch.syspath_prepend(str(SCRIPTS))
    gate = load("store_gate", monkeypatch)
    base = {"pipeline": "aggregate", "engine": "duckdb"}
    recs = [
        gate.run(base | {"protocol": p, "source": s, "rows": n, "batch": n // 4})
        for p, s in (("A", "static"), ("change", "delta"))
        for n in (4_000, 16_000)
    ]
    assert not [r["failed"] for r in recs if "failed" in r]
    for r in recs:
        assert r["sverify"] > 0 and r["py_heap_peak"] > 0
        assert len(r["seconds"]) == (4 if r["protocol"] == "A" else 1)
    assert recs[0]["state_rows"] == gate.bar.GROUPS
    lines, _ = gate.table(recs)
    rows = [line.split(" | ")[0].removeprefix("| ") for line in lines[2:]]
    assert rows.count("D") == 2 and rows.count("S") == 1 and rows.count("T") == 2


@pytest.mark.parametrize(
    ("small", "big", "result", "near"),
    [
        (10, 30, "pass (under 32 MB)", False),
        (100, 110, "pass", False),
        (100, 122, "pass", True),
        (100, 127, "FAIL", True),
        (100, 200, "FAIL", False),
    ],
)
def test_store_gate_row_d_bar(small, big, result, near, monkeypatch):
    """Row D's bar (ruling 461): 1.25×, flat under 32 MB at both sizes, and a
    row within 5 % of the bar is run once more."""
    monkeypatch.syspath_prepend(str(SCRIPTS))
    gate = load("store_gate", monkeypatch)
    assert gate.d_verdict(small * 2**20, big * 2**20) == (result, near)
