"""The writers render the checker's templates and build none of their own (#2721).

A template is the lowering table's (`--lowering-table`), or a case of one of its families with
its holes filled (`sverify.sql.lowering.entry`), proved in Lean. A writer that wrote one as a
Python literal would hold a second copy that no proof covers. This scans every writer module for
a template node built in
place: a dict display with the keys of a call (`"fn"` and `"args"`) or of a `CASE`
(`"if"` and `"then"`)."""

import ast
from pathlib import Path

import pytest

from _repo import ROOT, needs_repo

#: The writers: the SQL writer and its lowering interpreter, and each engine's package.
WRITERS = sorted(
    [*(ROOT / "python/src/sverify/sql").glob("*.py"), *ROOT.glob("engines/*/src/*/**/*.py")]
)

#: The key pairs of a template node (`LoweringExport.exprJson`).
NODES = ({"fn", "args"}, {"if", "then"})


def built_nodes(path: Path) -> list[int]:
    """The lines of `path` where a dict display has a template node's keys."""
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Dict):
            keys = {k.value for k in node.keys if isinstance(k, ast.Constant)}
            if any(n <= keys for n in NODES):
                out.append(node.lineno)
    return out


@needs_repo
def test_the_writers_are_found():
    names = {p.name for p in WRITERS}
    assert {"lowering.py", "dialect.py", "engine.py"} <= names, names


@needs_repo
@pytest.mark.parametrize("path", WRITERS, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_writer_builds_a_template(path):
    assert built_nodes(path) == [], f"{path}: build the template in Lean, fetch it with `entry`"


def test_the_scan_sees_a_built_template(tmp_path):
    # A writer that rebuilt `round(x, d)`'s zero template, as `round_to` once did.
    p = tmp_path / "w.py"
    p.write_text('t = {"if": {"fn": "lt", "args": [x, z]}, "then": z, "else": r}\n')
    assert built_nodes(p) == [1, 1]


def test_dtrunc_says_how_it_renders():
    # The variant is data on the entry (`Lowering.dtruncJson`, ruling 284 V4), not a shape the
    # writer recognises.
    from sverify.sql import lowering

    t = lowering.entry("duckdb", "Substrait.UnFn.dtrunc", 2)
    assert t is not None
    assert t["args"][0]["renders"] == "trunc"
    from sverify_duckdb.dialect import _dtrunc

    assert _dtrunc("x", "BIGINT") == "CAST(trunc(x) AS BIGINT)"
