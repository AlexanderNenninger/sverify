"""Which columns of a plan's result are hashes, and of what: a hash can't be proved
unique, so a report says so and names the columns to state a key on instead."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import Any

from sverify._plan_read import base_name, function_names
from sverify.plan_json import column_of

HASHES = ("md5", "sha256")


@dataclasses.dataclass(frozen=True, eq=False)
class _Column:
    """A column of a relation: a new one, equal to itself alone, or one that a projection
    computes from `parts`. A relation that passes a column on keeps it."""

    parts: tuple[_Column, ...] | None = None
    hashed: bool = False


def _columns(node: Any, functions: dict[int, str]) -> list[_Column]:
    ((kind, rel),) = node.items()
    if kind == "read":
        out = [_Column() for _ in rel["baseSchema"]["names"]]
    elif kind in ("filter", "sort", "fetch"):
        out = _columns(rel["input"], functions)
    elif kind == "project":
        out = _columns(rel["input"], functions)
        out = out + [_value(e, out, functions) for e in rel.get("expressions", [])]
    elif kind == "aggregate":
        of = _columns(rel["input"], functions)
        keys = rel.get("groupingExpressions") or [
            e for g in rel.get("groupings", []) for e in g.get("groupingExpressions", [])
        ]
        if len(rel.get("groupings", [])) > 1:
            raise KeyError("grouping sets")
        out = [_value(e, of, functions) for e in keys]
        out += [_Column() for _ in rel.get("measures", [])]
    elif kind in ("join", "cross"):
        if "SEMI" in rel.get("type", "") or "ANTI" in rel.get("type", ""):
            raise KeyError(rel["type"])
        out = _columns(rel["left"], functions) + _columns(rel["right"], functions)
    else:
        raise KeyError(kind)
    emit = rel.get("common", {}).get("emit")
    return out if emit is None else [out[i] for i in emit.get("outputMapping", [])]


def _value(e: Any, of: Sequence[_Column], functions: dict[int, str]) -> _Column:
    """The column that the expression `e` gives over the columns `of`."""
    if (at := column_of(e)) is not None:
        return of[at]
    call = e.get("scalarFunction")
    name = base_name(functions[call["functionReference"]]) if call else None
    parts: list[_Column] = []
    todo = [e]
    while todo:
        x = todo.pop()
        if isinstance(x, list):
            todo += reversed(x)
        elif isinstance(x, dict):
            if "subquery" in x or "windowFunction" in x or "outerReference" in x:
                return _Column()
            at = column_of(x)
            if at is None:
                todo += reversed(x.values())
            elif of[at] not in parts:
                parts.append(of[at])
    return _Column(tuple(parts), name in HASHES)


def hash_of(plan: Any, name: str) -> tuple[str, ...] | None:
    """None where the output column `name` of `plan` is no hash, or none that is seen; else
    the output columns it is computed from, in the order the hash reads them, and none of
    them where the result leaves one out."""
    try:
        root = plan["relations"][0]["root"]
        columns = _columns(root["input"], function_names(plan))
        named = dict(zip(root["names"], columns, strict=True))
    except (KeyError, IndexError, ValueError, RecursionError):
        return None  # a relation this doesn't read, or a plan too deep
    if name not in named or not named[name].hashed:
        return None
    found: list[str] = []

    def find(parts: Sequence[_Column]) -> bool:
        for part in parts:
            out = next((n for n, c in named.items() if c is part and n != name), None)
            if out is not None:
                found.append(out)
            elif not part.parts or not find(part.parts):
                return False
        return True

    return tuple(dict.fromkeys(found)) if find(named[name].parts or ()) else ()
