"""Sinks that sverify 0.12.1 wrote, under a release that writes another plan for the
same query (#5908). No stored value is wrong, so nothing marks such a node: it is
computed again, unless that would drop rows that its source has lost."""

from __future__ import annotations

import importlib.util
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from _engines import PROFILED
from sverify.nodes import SinkKept

pytest.importorskip("deltalake")
from deltalake import DeltaTable  # noqa: E402

DATA = Path(__file__).parent / "data" / "moved_plans"
SHAPES = (
    "greatest_product",
    "greatest_sum",
    "least_product",
    "greatestint_product",
    "greatestint_sum",
    "union_product",
)


@pytest.fixture
def nodes() -> Any:
    spec = importlib.util.spec_from_file_location("moved_nodes", DATA / "nodes.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def root(tmp_path: Path) -> Path:
    shutil.copytree(DATA / "tables-0.12.1", tmp_path / "t")
    return tmp_path / "t"


def stored(root: Path, shape: str) -> pa.Table:
    return pa.table(DeltaTable(str(root / shape)).to_pyarrow_table()).sort_by("k")


def value(nodes: Any, shape: str, k: int) -> Decimal:
    _, e, d, n = nodes.row(k)
    x = {
        "greatest": max(e, d),
        "least": min(e, d),
        "greatestint": max(e, Decimal(n)),
        "union": e if k <= 3 else d,
    }
    of = x[shape.split("_")[0]]
    return of + of if shape.endswith("sum") else of * of


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("shape", SHAPES)
def test_a_moved_plan_is_computed_again_over_a_source_that_kept_its_rows(
    nodes: Any, root: Path, shape: str, engine: str
) -> None:
    before = stored(root, shape)
    assert before.to_pylist() == [{"k": k, "v": value(nodes, shape, k)} for k in nodes.STORED]
    held = range(1, 7)  # and a new row
    started = str(nodes.node(shape, root, held).refresh(engine=engine).nodes[0].started)
    assert started.startswith("computed: ") and "0.12.1" in started
    after = stored(root, shape)
    assert after.to_pylist() == [{"k": k, "v": value(nodes, shape, k)} for k in held]
    assert after.schema.field("v").type.precision > before.schema.field("v").type.precision
    done = nodes.node(shape, root, held).refresh(engine=engine)
    assert str(done.nodes[0].started).startswith("resumed")
    assert done.writes[0].mode == "skipped"


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("shape", SHAPES)
def test_a_moved_plan_over_a_source_that_lost_rows_leaves_the_sink(
    nodes: Any, root: Path, shape: str, engine: str
) -> None:
    before, version = stored(root, shape), DeltaTable(str(root / shape)).version()
    with pytest.raises(SinkKept):
        nodes.node(shape, root, range(2, 7)).refresh(engine=engine)
    assert DeltaTable(str(root / shape)).version() == version
    assert stored(root, shape).equals(before)
