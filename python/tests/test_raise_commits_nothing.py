"""An engine that raises commits nothing (#1130, obligation 4).

`docs/trusted-base.md` lists it beside `Engine.Runs`: the theorem says
nothing about a run that raises, so the sink must be left as it was. Each
sink kind is checked twice: an engine error a refresh raises (the engine's
runner fails mid-run), and a run-time check that fires (the node is held,
ruling 258). Spark's ANSI raise reaches the same path through its runner.
"""

from __future__ import annotations

import dataclasses
import warnings
from collections.abc import Callable
from typing import Any

import pyarrow as pa
import pytest
from deltalake import DeltaTable
from ibis import _

import sverify as sv
from sverify import _plugins
from sverify.errors import PreconditionError
from sverify.incremental import Changes
from sverify.io import DeltaSink, StaticSource, sink_from


def _table(rows: list[tuple[int, float]]) -> pa.Table:
    return pa.table({"id": [r[0] for r in rows], "value": [r[1] for r in rows]})


def _delta(tmp_path) -> tuple[Any, Callable[[], Any]]:
    path = str(tmp_path / "out")

    def state():
        t = DeltaTable(path)
        return t.version(), sorted(t.to_pyarrow_table().to_pylist(), key=lambda r: r["id"])

    return DeltaSink(path), state


def _iceberg(tmp_path) -> tuple[Any, Callable[[], Any]]:
    pytest.importorskip("pyiceberg")
    from pyiceberg.catalog.sql import SqlCatalog

    from sverify.io import IcebergSink

    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")

    def state():
        t = cat.load_table("db.out")
        snap = t.current_snapshot()
        rows = t.scan().to_arrow().to_pylist()
        return snap.snapshot_id if snap else None, sorted(rows, key=lambda r: r["id"])

    return IcebergSink(cat, "db.out"), state


def _custom(tmp_path) -> tuple[Any, Callable[[], Any]]:
    written: list[pa.Table] = []

    def state():
        return len(written), sorted(written[-1].to_pylist(), key=lambda r: r["id"])

    return sink_from(written.append, name="out"), state


SINKS = {"delta": _delta, "iceberg": _iceberg, "custom": _custom}


def _node(src: StaticSource, sink: Any) -> Any:
    @sv.transform(requires={"t": [_.value >= 0]}, ensures=[_.scaled.isnull() | (_.scaled >= 0)])
    def scaled(t):
        return t.select("id", scaled=t.value * 1e300)

    return src.pipe(scaled).write(sink)


@pytest.mark.parametrize("kind", SINKS)
def test_an_engine_error_commits_nothing(tmp_path, monkeypatch, kind):
    sink, state = SINKS[kind](tmp_path)
    src = StaticSource(_table([(1, 1.0)]), name="t")
    node = _node(src, sink)
    assert node.refresh().outcome == "ok"
    before = state()

    duckdb = _plugins.find("duckdb")
    assert duckdb is not None and duckdb.runtime is not None

    def fails(*args, **kwargs):
        raise RuntimeError("the engine died mid-run")

    class Failing(duckdb.runtime):  # type: ignore[name-defined, misc]
        run = staticmethod(fails)

    found = {**_plugins.plugins(), "duckdb": dataclasses.replace(duckdb, runtime=Failing)}
    monkeypatch.setattr(_plugins, "plugins", lambda: found)
    src.apply(Changes(inserts=_table([(2, 2.0)])))
    # The batch's checked plan is the first to run: a plan that raises refuses
    # the batch, with the engine's error (ruling 482, G3; amendment P).
    with pytest.raises(PreconditionError, match="died mid-run"):
        node.refresh()
    assert state() == before


@pytest.mark.parametrize("kind", SINKS)
def test_a_fired_check_commits_nothing(tmp_path, kind):
    sink, state = SINKS[kind](tmp_path)
    src = StaticSource(_table([(1, 1.0)]), name="t")
    node = _node(src, sink)
    assert node.refresh().outcome == "ok"
    before = state()
    src.apply(Changes(inserts=_table([(2, 1e200)])))  # overflows to infinity
    assert node.refresh().outcome == "held"
    assert state() == before


@pytest.mark.parametrize("policy", ["hold", "quarantine"])
def test_an_engine_error_in_a_check_is_never_held(monkeypatch, policy):
    """A check plan that raises is no answer: it refuses the refresh with the
    engine's error, whatever the condition's policy, and holds or sets aside
    nothing (ruling 482, amendment P, X1). The engine fails in the checked
    plan of the batch, as `checked_counts` reports it."""
    from sverify import contracts

    sink, state = _custom(None)

    @sv.transform(requires={"t": [_.value >= 0]}, on_violation=policy)
    def kept(t):
        return t.select("id", "value")

    src = StaticSource(_table([(1, 1.0)]), name="t")
    node = src.pipe(kept).write(sink)
    assert node.refresh().outcome == "ok"
    before = state()
    real = contracts.checked_counts
    died = RuntimeError("the engine died mid-run")

    def fails(*args, **kwargs):
        return [(c, None, died, True) for c, _n, _e, _p in real(*args, **kwargs)]

    monkeypatch.setattr(contracts, "checked_counts", fails)
    src.apply(Changes(inserts=_table([(2, 2.0)])))
    with pytest.raises(PreconditionError, match="died mid-run") as e:
        node.refresh()
    assert e.value.condition is None
    assert state() == before
