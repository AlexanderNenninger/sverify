"""Stored quotients of doubles on Polars (#5996): it multiplied many rows by the divisor's
reciprocal and divided a single row, so a small change could not take back a stored row."""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.nodes import SinkKept

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from sverify.io import DeltaSink, DeltaSource  # noqa: E402

DATA = Path(__file__).parent / "data" / "polars_division"
CHANGED = "sverify changed what this plan computes (#5996)"
N = 5000


def stored(path: Path) -> dict[int, float]:
    """The sink's rows by id, each id once."""
    table = pa.table(DeltaTable(str(path)).to_pyarrow_table())
    ids, values = (c.to_pylist() for c in table.columns)
    assert len(set(ids)) == len(ids)
    return dict(zip(ids, values, strict=True))


@pytest.mark.parametrize("size", [1, 3, N // 2])
@pytest.mark.parametrize("change", ["update", "delete"])
@pytest.mark.backend("polars")
def test_a_change_takes_back_its_rows(tmp_path: Path, change: str, size: int) -> None:
    """After a build of many rows, whose quotients the reciprocal would round otherwise."""
    x = [49.0 * i for i in range(N)]
    source, sink = str(tmp_path / "in"), tmp_path / "out"
    table = pa.table({"i": pa.array(range(N), pa.int64()), "x": x})
    write_deltalake(source, table, configuration={"delta.enableChangeDataFeed": "true"})

    @sv.transform()
    def quotient(t: Any) -> Any:
        return t.select("i", q=t.x / 49.0)

    node = DeltaSource(source, name="t").pipe(quotient).write(DeltaSink(str(sink)))
    node.refresh(engine="polars")
    want = {i: float(i) for i in range(N)}
    assert stored(sink) == want
    for start in (0, N // 2):
        ids = range(start, start + size)
        where = f"i >= {ids.start} AND i < {ids.stop}"
        if change == "update":
            DeltaTable(source).update(updates={"x": "x + 1.0"}, predicate=where)
            want |= {i: (49.0 * i + 1.0) / 49.0 for i in ids}
        else:
            DeltaTable(source).delete(where)
            want = {i: q for i, q in want.items() if i not in ids}
        (done,) = node.refresh(engine="polars").nodes
        assert str(done.started).startswith("resumed")
        assert stored(sink) == want


@pytest.fixture
def nodes() -> Any:
    spec = importlib.util.spec_from_file_location("division_nodes", DATA / "nodes.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """Sinks that 0.12.1 stored on Polars."""
    shutil.copytree(DATA / "tables-0.12.1", tmp_path / "t")
    return tmp_path / "t"


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("change", [None, "update", "delete"])
def test_a_sink_from_0_12_1_is_computed_again_once(
    nodes: Any, root: Path, engine: str, change: str | None
) -> None:
    want = {i: float(i) for i in nodes.IDS}
    before = stored(root / "quotient")
    assert before.keys() == want.keys() and all(before[i] != want[i] for i in want)
    if change == "update":
        DeltaTable(str(root / "in")).update(updates={"x": "98.0"}, predicate="i = 3")
        want[3] = 2.0
    elif change == "delete":
        DeltaTable(str(root / "in")).delete("i = 3")
        del want[3]
    (done,) = nodes.node("quotient", root).refresh(engine=engine).nodes
    assert CHANGED in str(done.started)
    assert stored(root / "quotient") == want
    (done,) = nodes.node("quotient", root).refresh(engine=engine).nodes
    assert str(done.started).startswith("resumed")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_node_that_does_not_divide_resumes(nodes: Any, root: Path, engine: str) -> None:
    (done,) = nodes.node("plain", root).refresh(engine=engine).nodes
    assert str(done.started).startswith("resumed")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_source_that_may_forget(nodes: Any, root: Path, engine: str) -> None:
    """With every row still there, the stored quotients are the same rows as the exact ones, up
    to the rounding that the comparison allows. A row that the source lost stops the refresh."""
    before = stored(root / "forgets")
    with pytest.raises(SinkKept) as e:
        nodes.node("forgets", root, held=nodes.IDS[2:]).refresh(engine=engine)
    assert e.value.rows is not None and "new sink" in str(e.value)
    assert stored(root / "forgets") == before
    (done,) = nodes.node("forgets", root).refresh(engine=engine).nodes
    assert CHANGED in str(done.started)
    assert stored(root / "forgets") == {i: float(i) for i in nodes.IDS}
