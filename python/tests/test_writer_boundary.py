"""One writer boundary (#4641, slice 3; ruling 482, F4): every path that writes
SQL or runs a plan reaches the writer through `writer_plan`, which applies the
dialect's refusals (`Dialect.refuse_plan`) to the plan it hands on, a warm
cache included (#4606)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify.engine import connect, put_table
from sverify.engines.plan import to_sql
from sverify.errors import SverifyError
from sverify.nodes import Node
from sverify.sql import dialect_of

T = ibis.table({"x": "int64"}, name="t")


def _reads_t(plan: dict) -> bool:
    return '"names": ["t"]' in json.dumps(plan)


@pytest.fixture
def refusing(monkeypatch) -> Callable[[], None]:
    """DuckDB's dialect, made to refuse every plan that reads `t` once the
    returned switch is called: what ran before warmed every cache."""
    cls = type(dialect_of("duckdb"))
    real = cls.refuse_plan

    def switch() -> None:
        def refuse_plan(self: Any, plan: dict) -> None:
            if _reads_t(plan):
                raise ValueError("the spy refuses the plan")
            real(self, plan)

        monkeypatch.setattr(cls, "refuse_plan", refuse_plan)

    return switch


def _con():
    con = connect()
    put_table(con, "t", pa.table({"x": pa.array([1, 2], pa.int64())}))
    return con


def _report():
    return sv.verify(T.distinct(), requires={"t": [_.x >= 0, sv.unique("x")]})


def _plan() -> str:
    plan = _report().internal_plan
    assert plan is not None
    return plan


_PATHS: dict[str, Callable[[], object]] = {
    "engines.plan.to_sql": lambda: to_sql(_plan(), "duckdb"),
    "engines.run": lambda: sv.engines.run(_con(), _plan(), "duckdb"),
    "Node.to_sql without a report": lambda: Node("n", T.select("x"), []).to_sql("duckdb"),
    "Report.to_sql": lambda: _report().to_sql("duckdb"),
    "Report.to_sql(optimize=True)": lambda: _report().to_sql("duckdb", optimize=True),
    "Report.run": lambda: _report().run(_con(), "duckdb"),
    "Report.check_inputs": lambda: _report().check_inputs(_con(), "duckdb"),
}


@pytest.mark.parametrize("path", list(_PATHS))
def test_every_write_and_run_path_keeps_the_dialects_refusal(path, refusing):
    _PATHS[path]()  # warm: every cache holds what this path writes
    refusing()
    with pytest.raises(SverifyError, match="the spy refuses the plan"):
        _PATHS[path]()


# -- who reaches the writer and the runners ------------------------------------

#: Where each way to an engine is taken, as `(module, function)`: past the
#: boundary (`writer_plan`) only. The SQL writer's own package and an engine's
#: runner, which renders the plan it was handed, stand behind it.
_ALLOWED = {
    "renderer": {
        ("sverify/engine.py", "write_sql"),
        ("sverify/sql/__init__.py", "<module>"),
    },
    "runtime.run": {("sverify/engine.py", "_run_plan")},
    "run_tables": {
        ("sverify/engine.py", "run_guard_free"),
        ("sverify/engine.py", "runs_guard_free"),  # asks whether the hook is there, runs nothing
        ("sverify/partition.py", "run_sharded"),
        ("sverify/testing.py", "duckdb_rows"),
    },
    "run_guard_free": {("sverify/report.py", "run_one")},
}


def _uses(path: Path, rel: str) -> list[tuple[str, tuple[str, str]]]:
    """Each use in `path` of a way to an engine, with where it is."""
    import ast

    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[tuple[str, tuple[str, str]]] = []

    def walk(node: ast.AST, where: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = (
                child.name if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef) else where
            )
            if isinstance(child, ast.ImportFrom) and child.module in (
                "sverify.sql",
                "sverify.sql.core",
            ):
                if any(a.name == "to_sql" for a in child.names):
                    found.append(("renderer", (rel, where)))
            elif isinstance(child, ast.Attribute):
                if child.attr == "run_tables":
                    found.append(("run_tables", (rel, where)))
                elif child.attr == "run" and getattr(child.value, "id", None) == "runtime":
                    found.append(("runtime.run", (rel, where)))
            elif isinstance(child, ast.Call) and getattr(child.func, "id", None) == (
                "run_guard_free"
            ):
                found.append(("run_guard_free", (rel, where)))
            walk(child, inner)

    walk(tree, "<module>")
    return found


def test_only_the_boundarys_adapters_reach_the_writer_and_the_runners():
    """Ruling 482, F4: a new path to SQL or to an engine goes through
    `writer_plan`, so the dialect's refusals and the shims hold on it."""
    src = Path(sv.__file__).parent
    stray = [
        (way, where)
        for path in sorted(src.rglob("*.py"))
        for way, where in _uses(path, path.relative_to(src.parent).as_posix())
        if where not in _ALLOWED[way]
    ]
    assert not stray, stray
