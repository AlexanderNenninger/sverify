"""`sverify suggest`: write the preconditions a proof needs
(`Report.needs`) into the `requires=` of each transform's decorator (#744)."""

from __future__ import annotations

import ast
import inspect
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from sverify.cli._findings import _same_file

if TYPE_CHECKING:
    from typing import Any as Needed  # `Report.needs` items

    from sverify.cli._discover import Checked


@dataclass
class Fix:
    """The preconditions one transform needs, per parameter, as the code
    `requires=` takes, and whether `apply` could place them."""

    transform: str
    handle: object
    """The transform itself: two transforms may share a name."""
    conditions: dict[str, list[str]]
    placed: bool = False
    why: str | None = None
    edits: list[tuple[int, int, str]] = field(default_factory=list)
    """The edits that place it, as byte ranges of the file and their new
    text; the `from ibis import _` it needs is among them."""


@dataclass
class Plan:
    fixes: list[Fix] = field(default_factory=list)
    text: str | None = None
    """The file with the fixes placed, if any were."""


def condition_code(n: Needed, dialect: str) -> str:
    """`n` as the code a `requires=` list takes: the Python of an Ibis
    condition (`Needed.code`, which lets NULL pass where its SQL does), or the SQL as a string
    for a SQL transform."""
    if dialect != "ibis" or n.column is None or n.op is None:
        return repr(n.sql)
    return n.code


def fixes(checked: list[Checked]) -> list[Fix]:
    """The fixes each transform needs, one per transform, from every
    application's `Report.needs`."""
    out: dict[int, Fix] = {}
    for c in checked:
        if c.report is None or not c.report.needs:
            continue
        fix = out.setdefault(id(c.transform), Fix(c.name, c.transform, {}))
        for n in c.report.needs:
            param = c.params.get(n.table, n.table)
            code = condition_code(n, c.report._dialect)
            codes = fix.conditions.setdefault(param, [])
            if code not in codes:
                codes.append(code)
    return list(out.values())


def place(path: Path, checked: list[Checked]) -> Plan:
    """The file at `path` with each transform's needed preconditions added
    to its decorator's `requires=`."""
    plan = Plan(fixes(checked))
    if path.suffix == ".sql":
        for fix in plan.fixes:
            fix.why = f"{path.name} is SQL: it has no requires= to place the conditions in"
        return plan
    if not plan.fixes:
        return plan
    source = path.read_bytes()
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))

    def at(lineno: int, col: int) -> int:
        return starts[lineno - 1] + col

    edits: list[tuple[int, int, str]] = []
    imports: list[tuple[int, int, str]] = []
    for fix in plan.fixes:
        t = fix.handle
        call = _decorator(tree, t, path)
        if call is None:
            fix.why = f"no @transform(...) decorator of {fix.transform} in {path.name}"
            continue
        n_params = len(inspect.signature(t.fn).parameters)  # type: ignore[attr-defined]
        edit = _requires_edit(call, fix.conditions, at, n_params)
        if isinstance(edit, str):
            fix.why = edit
            continue
        edits += edit
        fix.placed, fix.edits = True, list(edit)
        if not _imports_underscore(tree) and any(
            _uses_underscore(c) for cs in fix.conditions.values() for c in cs
        ):
            imported = _import_edit(tree, call, at)
            fix.edits.append(imported)
            imports.append(imported)
    if not edits:
        return plan
    if imports:  # the earliest import precedes every use
        edits.append(min(imports))
    out = source
    for start, end, text in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
        out = out[:start] + text.encode() + out[end:]
    try:
        ast.parse(out)
    except SyntaxError as e:
        for fix in plan.fixes:
            if fix.placed:
                fix.placed, fix.edits = False, []
                fix.why = f"the edit would not parse ({e.msg}): add the conditions by hand"
        return plan
    plan.text = out.decode()
    return plan


def _decorator(tree: ast.Module, t: object, path: Path) -> ast.Call | None:
    """The `@transform(...)` of `t` in `path`; None if `t` is defined in
    another file, whose same-named function here is another transform (#6002)."""
    fn = getattr(t, "fn", None)
    home = getattr(getattr(fn, "__code__", None), "co_filename", None)
    if home is not None and not _same_file(home, path):
        return None
    name = getattr(fn, "__name__", None)
    first = getattr(getattr(fn, "__code__", None), "co_firstlineno", None)
    found: list[tuple[bool, ast.Call]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == name:
            for d in node.decorator_list:
                if not isinstance(d, ast.Call):
                    continue
                f = d.func
                if (getattr(f, "attr", None) or getattr(f, "id", None)) == ("transform"):
                    lines = {node.lineno, *(x.lineno for x in node.decorator_list)}
                    found.append((first in lines, d))
    found.sort(key=lambda f: not f[0])
    return found[0][1] if found else None


def _key(param: str) -> str:
    return json.dumps(param)


def _seq(codes: list[str]) -> str:
    return ", ".join(codes)


def _requires_edit(call: ast.Call, conds: dict[str, list[str]], at, n_params: int):
    kw = next((k for k in call.keywords if k.arg == "requires"), None)
    value = kw.value if kw is not None else (call.args[0] if call.args else None)
    if value is None:
        text = "{" + ", ".join(f"{_key(p)}: [{_seq(cs)}]" for p, cs in conds.items()) + "}"
        if call.keywords:
            first = call.keywords[0]
            pos = at(first.lineno, first.col_offset)
            return [(pos, pos, f"requires={text}, ")]
        end = at(call.end_lineno, call.end_col_offset) - 1
        return [(end, end, f"requires={text}")]
    if isinstance(value, ast.List | ast.Tuple):
        if n_params != 1 or len(conds) != 1:
            return "requires= is a list, but the conditions are on several inputs"
        return [_append(value, next(iter(conds.values())), at)]
    if not isinstance(value, ast.Dict):
        return "requires= is not a literal dict or list: add the conditions by hand"
    if None in value.keys:
        return "requires= unpacks another dict (`**`): add the conditions by hand"
    edits = []
    keys = {
        k.value: v
        for k, v in zip(value.keys, value.values, strict=True)
        if isinstance(k, ast.Constant) and isinstance(k.value, str)
    }
    missing = []
    for param, codes in conds.items():
        v = keys.get(param)
        if v is None:
            missing.append(f"{_key(param)}: [{_seq(codes)}]")
        elif isinstance(v, ast.List | ast.Tuple):
            edits.append(_append(v, codes, at))
        else:
            return f"requires[{param!r}] is not a literal list: add the conditions by hand"
    if missing:
        if value.values:  # after the last value, so a trailing comma stays valid
            last = value.values[-1]
            pos = at(last.end_lineno, last.end_col_offset)
            edits.append((pos, pos, ", " + ", ".join(missing)))
        else:
            end = at(value.end_lineno, value.end_col_offset) - 1
            edits.append((end, end, ", ".join(missing)))
    return edits


def _append(seq: ast.List | ast.Tuple, codes: list[str], at) -> tuple[int, int, str]:
    if seq.elts:
        last = seq.elts[-1]
        pos = at(last.end_lineno, last.end_col_offset)
        return (pos, pos, ", " + _seq(codes))
    end = at(seq.end_lineno, seq.end_col_offset) - 1
    # `(c)` is no tuple: a lone element takes a trailing comma.
    comma = "," if isinstance(seq, ast.Tuple) and len(codes) == 1 else ""
    return (end, end, _seq(codes) + comma)


def _imports_underscore(tree: ast.Module) -> bool:
    return any(
        isinstance(n, ast.ImportFrom)
        and n.module == "ibis"
        and any(a.name == "_" and a.asname is None for a in n.names)
        for n in tree.body
    )


def _uses_underscore(code: str) -> bool:
    return code.lstrip("(").startswith(("_.", "_["))


def _import_edit(tree: ast.Module, call: ast.Call, at) -> tuple[int, int, str]:
    """`from ibis import _` where it precedes the decorator holding `call`:
    after the last import above that definition, else just above it (below
    any module docstring and `__future__` import, which come first)."""

    def start(n: ast.stmt) -> int:
        return min([n.lineno, *(d.lineno for d in getattr(n, "decorator_list", []))])

    top = next(n for n in tree.body if start(n) <= call.lineno <= n.end_lineno)  # type: ignore[operator]
    first = start(top)
    above = [
        n
        for n in tree.body
        if isinstance(n, ast.Import | ast.ImportFrom) and n.end_lineno < first  # type: ignore[operator]
    ]
    if above:
        pos = at(above[-1].end_lineno, above[-1].end_col_offset)  # type: ignore[arg-type]
        return (pos, pos, "\nfrom ibis import _")
    pos = at(first, 0)
    return (pos, pos, "from ibis import _\n")
