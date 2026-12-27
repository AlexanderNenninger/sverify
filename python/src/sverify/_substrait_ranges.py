"""The overflow guard of a RANGE frame at Substrait's boundary (#6165, ruling 633).

Internal: not part of sverify's public API. An engine computes a RANGE frame's bound in
its integer key's type, and a bound past the type's end is an error. Inside sverify each
such frame has a guard, a filter directly above its windows (`plan_json.range_checked`).
Substrait has no function that raises, and leaves open what the bound's `add` or
`subtract` does there (ST-20). So an export of a plan whose guards can't raise leaves
them out (`without_guards`), and an import puts them back (`with_guards`): the
Substrait text is the one place where such a frame has none."""

from __future__ import annotations

import copy
import itertools
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any

import ibis.expr.datatypes as dt

from sverify import plan_json
from sverify._plan_read import column_names, function_names
from sverify._substrait_shims import Builder
from sverify._unsupported import RANGE_GUARD

if TYPE_CHECKING:
    from sverify.substrait_export import Ty

type Json = dict[str, Any]

_INTS = {"i8": dt.int8, "i16": dt.int16, "i32": dt.int32, "i64": dt.int64}
#: The mark `_inputs` gives a projection of a plan's copy.
_MARK = "sverify_mark"


def _rels(node: Any, kind: str) -> Iterator[Json]:
    """The relations of `kind` in `node`, a subquery's too, each before those below it."""
    if isinstance(node, list):
        for v in node:
            yield from _rels(v, kind)
    elif isinstance(node, dict):
        if isinstance(node.get(kind), dict) and "input" in node[kind]:
            yield node
        for v in list(node.values()):
            yield from _rels(v, kind)


def _frames(project: Json) -> list[Json]:
    """The windows of `project` whose RANGE frame has an offset."""
    windows = [w for e in project.get("expressions", []) if (w := e.get("windowFunction"))]
    return [w for w in windows if plan_json.range_offsets(w) and len(w.get("sorts", [])) == 1]


def _refuse_unread(plan: Json) -> None:
    """Refuse a frame that the checker reads and `with_guards` can't guard. sverify writes
    none, but a plan that is read back may be another's."""
    direct = {
        id(e["windowFunction"])
        for r in _rels(plan["relations"], "project")
        for e in r["project"].get("expressions", [])
        if "windowFunction" in e
    }
    for w in _windows(plan["relations"]):
        for b in ("lowerBound", "upperBound"):
            # The checker takes the offset as 0 there.
            if any("offsetExpr" in s for s in w.get(b, {}).values() if isinstance(s, dict)):
                raise ValueError(
                    "the plan has a window frame with an offsetExpr, which sverify doesn't read: "
                    "write a constant offset as offset"
                )
        if id(w) not in direct and any(plan_json.range_offsets(w)):
            raise ValueError(
                "the plan has a window with a RANGE frame and an offset inside another "
                "expression, whose bound sverify can't check there: compute the window in a "
                "projection of its own"
            )


def _windows(node: Any) -> Iterator[Json]:
    """The window functions in `node`."""
    if isinstance(node, dict):
        if isinstance(w := node.get("windowFunction"), dict):
            yield w
        node = list(node.values())
    if isinstance(node, list):
        for v in node:
            yield from _windows(v)


def _inputs(plan: Json) -> list[list[Ty]]:
    """The input's column types of each projection of `plan`, in the order of `_rels`."""
    from sverify.substrait_export import _Typer

    marked = copy.deepcopy(plan)
    for k, r in enumerate(_rels(marked["relations"], "project")):
        r["project"][_MARK] = k
    found: dict[int, list[Ty]] = {}

    class Typer(_Typer):
        def _rel(self, kind: str, b: Json) -> list[Ty]:
            out = super()._rel(kind, b)
            if _MARK in b:
                found[b[_MARK]] = out[: len(out) - len(b.get("expressions", []))]
            return out

    Typer(marked, wrap=False).run()
    return [found[k] for k in range(len(found))]


def _column(rel: Json, i: int, widths: dict[int, int]) -> str | None:
    """The name of the table column that column `i` of `rel` is, None for a computed one."""
    [(kind, body)] = rel.items()
    if (emit := (body.get("common") or {}).get("emit")) is not None:
        i = emit["outputMapping"][i]
    if kind == "read":
        return column_names(body["baseSchema"])[i]
    if kind in ("filter", "fetch", "sort") or (kind == "project" and i < widths[id(body)]):
        return _column(body["input"], i, widths)
    return None


def with_guards(plan: Json) -> tuple[Json, list[Json]]:
    """`plan`, which has no guards, with one above each projection of windows that needs it,
    as the frontends write it; and those frames, by key, key type and offsets. ValueError
    where a frame can't have one (`_refuse_unread`)."""
    _refuse_unread(plan)
    if not any(_frames(r["project"]) for r in _rels(plan["relations"], "project")):
        return plan, []
    out = copy.deepcopy(plan)
    builder = Builder(out)
    projects = list(zip(_rels(out["relations"], "project"), _inputs(plan), strict=True))
    widths = {id(r["project"]): len(cols) for r, cols in projects}
    found = []
    for rel, cols in projects:
        project = rel["project"]
        with plan_json.compiling() as compiler:
            guards = []
            for w in _frames(project):
                [key] = w["sorts"]
                i = plan_json.column_of(key["expr"])
                if i is None:
                    raise ValueError("the key of a RANGE frame with an offset is not a column")
                if (kind := cols[i].name) not in _INTS:
                    continue
                guard = plan_json.range_guard(w, key, _INTS[kind])
                if guard is None:
                    continue
                guards.append(guard)
                frame = {
                    "key": _column(project["input"], i, widths) or f"computed column {i}",
                    "type": kind,
                    **{b: w[b] for b in ("lowerBound", "upperBound") if b in w},
                }
                if frame not in found:
                    found.append(frame)
            bare = {k: v for k, v in project.items() if k != "common"}
            checked = plan_json.range_checked({"project": bare}, guards)
        if "filter" not in checked:
            continue
        names = {a: n for n, a in compiler.functions.items()}
        checked["filter"]["condition"] = _called(
            checked["filter"]["condition"], {a: builder.fn(n) for a, n in names.items()}
        )
        if "common" in project:
            checked["filter"]["common"] = project["common"]
        # In place, so that the guard of a window below, which comes later, lands in this one.
        rel.clear()
        rel.update(checked)
    return out, found


def _called(node: Any, functions: Mapping[int, int | str]) -> Any:
    """`node` with `functions`' value for each function it calls."""
    if isinstance(node, dict):
        return {
            k: functions[v] if k == "functionReference" else _called(v, functions)
            for k, v in node.items()
        }
    if isinstance(node, list):
        return [_called(v, functions) for v in node]
    return node


def without_guards(plan: Json) -> tuple[Json, list[Json]] | None:
    """`plan` without the guards of its RANGE frames, and those frames (`with_guards`). None
    where a frame has no guard, or one of another form: they are recognised by building them,
    since only the guard of the frame's own key and offsets says that its bound stays in the
    key's type."""
    if not any(_frames(r["project"]) for r in _rels(plan["relations"], "project")):
        return plan, []
    out = copy.deepcopy(plan)
    for rel in _rels(out["relations"], "filter"):
        below = rel["filter"]["input"]
        if "project" not in below or not _frames(below["project"]):
            continue
        if RANGE_GUARD not in _texts(rel["filter"]["condition"]):
            continue
        project = {**below["project"]}
        if "common" in rel["filter"]:
            project["common"] = rel["filter"]["common"]
        rel.clear()
        rel["project"] = project
    again, frames = with_guards(out)
    same = [_called(p["relations"], function_names(p)) for p in (again, plan)]
    return (out, frames) if same[0] == same[1] else None


def _texts(node: Any) -> set[str]:
    """The text constants in `node`."""
    if isinstance(node, dict):
        own = {node["string"]} if isinstance(node.get("string"), str) else set()
        return own.union(*map(_texts, node.values()))
    if isinstance(node, list):
        return set(itertools.chain.from_iterable(map(_texts, node)))
    return set()
