"""The writers render the checker's templates and build none of their own (#2721).

A template is the lowering table's (`--lowering-table`), or a case of one of its families with
its holes filled (`sverify.sql.lowering.entry`), proved in Lean. A writer that wrote one as a
Python literal would hold a second copy that no proof covers. This scans every writer module for
a template node built in
place: a dict display with the keys of a call (`"fn"` and `"args"`) or of a `CASE`
(`"if"` and `"then"`). A clause of a Substrait plan's `CASE` has those two keys too, inside
`"ifThen"`: that is a plan a SQL lift builds, no template."""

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
    tree = ast.parse(path.read_text(encoding="utf-8"))
    dicts = [n for n in ast.walk(tree) if isinstance(n, ast.Dict)]
    clauses = {c for d in dicts for c in plan_clauses(d)}
    for node in dicts:
        keys = {k.value for k in node.keys if isinstance(k, ast.Constant)}
        if any(n <= keys for n in NODES) and node not in clauses:
            out.append(node.lineno)
    return out


def plan_clauses(node: ast.Dict) -> list[ast.expr]:
    """The clauses of `node`, where it is `{"ifThen": {"ifs": [...], ...}}`: the elements of
    the list, or the one a comprehension repeats."""

    def at(d: ast.expr, key: str) -> list[ast.expr]:
        pairs = zip(d.keys, d.values, strict=True) if isinstance(d, ast.Dict) else ()
        return [v for k, v in pairs if isinstance(k, ast.Constant) and k.value == key]

    ifs = [v for case in at(node, "ifThen") for v in at(case, "ifs")]
    return [
        c
        for v in ifs
        for c in (v.elts if isinstance(v, ast.List) else [getattr(v, "elt", v)])
        if isinstance(c, ast.Dict) and {getattr(k, "value", None) for k in c.keys} == {"if", "then"}
    ]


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


def test_the_scan_passes_a_plans_case(tmp_path):
    p = tmp_path / "w.py"
    p.write_text(
        'a = {"ifThen": {"ifs": [{"if": c, "then": v} for c, v in cases], "else": e}}\n'
        'b = {"ifThen": {"ifs": [{"if": c, "then": v}], "else": e}}\n'
        # A template inside a clause is still one, and so is a clause outside `ifThen`.
        'c = {"ifThen": {"ifs": [{"if": c, "then": {"if": x, "then": y}}], "else": e}}\n'
        'd = [{"if": c, "then": v}]\n'
    )
    assert sorted(built_nodes(p)) == [3, 4]


def test_dtrunc_says_how_it_renders():
    # The variant is data on the entry (`Lowering.dtruncJson`, ruling 284 V4), not a shape the
    # writer recognises.
    from sverify.sql import lowering

    t = lowering.entry("duckdb", "Substrait.UnFn.dtrunc", 2)
    assert t is not None
    assert t["args"][0]["renders"] == "trunc"
    from sverify_duckdb.dialect import _dtrunc

    assert _dtrunc("x", "BIGINT") == "CAST(trunc(x) AS BIGINT)"
