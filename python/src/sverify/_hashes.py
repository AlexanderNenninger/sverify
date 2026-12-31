"""Which columns of a plan's result are hashes, and of what: a key of the columns a hash is
computed from doesn't make the hash one, so a report says so and names those columns."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import Any

from sverify._plan_read import base_name, column_names, function_names, objects
from sverify.plan_json import column_of

HASHES = ("md5", "sha256")


@dataclasses.dataclass(frozen=True, eq=False)
class _Column:
    """A column of a relation: a new one, equal to itself alone, or one that a projection
    computes from `parts`. A relation that passes a column on keeps it."""

    parts: tuple[_Column, ...] | None = None
    hashed: bool = False


class _Reader:
    """The columns of a plan's relations."""

    def __init__(self, functions: dict[int, str]) -> None:
        self.functions = functions
        #: What a `GROUP BY` or a window's partitions have alone. That can make a hash a key
        #: (`QUALIFY ROW_NUMBER() OVER (PARTITION BY h …) = 1`).
        self.alone: list[_Column] = []

    def is_hash(self, c: _Column) -> bool:
        """`c` is a hash, and no grouping by the same columns' hash can make it a key."""
        return c.hashed and not any(a.hashed and a.parts == c.parts for a in self.alone)

    def columns(self, node: Any) -> list[_Column]:
        ((kind, rel),) = node.items()
        if kind == "read":
            out = [_Column() for _ in column_names(rel["baseSchema"])]
        elif kind in ("filter", "sort", "fetch"):
            out = self.columns(rel["input"])
        elif kind == "project":
            out = self.columns(rel["input"])
            for e in objects(rel.get("expressions", [])):
                partitions = e.get("windowFunction", {}).get("partitions", [])
                if len(partitions) == 1:
                    self.alone.append(self.value(partitions[0], out))
            out = out + [self.value(e, out) for e in rel.get("expressions", [])]
        elif kind == "aggregate":
            of = self.columns(rel["input"])
            groupings = rel.get("groupings", [])
            if len(groupings) > 1:
                raise KeyError("grouping sets")
            keys = rel.get("groupingExpressions") or [
                e for g in groupings for e in g.get("groupingExpressions", [])
            ]
            out = [self.value(e, of) for e in keys]
            if len(out) == 1:
                self.alone += out
            out += [_Column() for _ in rel.get("measures", [])]
        elif kind in ("join", "cross"):
            if "SEMI" in rel.get("type", "") or "ANTI" in rel.get("type", ""):
                raise KeyError(rel["type"])
            out = self.columns(rel["left"]) + self.columns(rel["right"])
        else:
            raise KeyError(kind)
        emit = rel.get("common", {}).get("emit")
        return out if emit is None else [out[i] for i in emit.get("outputMapping", [])]

    def value(self, e: Any, of: Sequence[_Column]) -> _Column:
        """The column that the expression `e` gives over the columns `of`."""
        if (at := column_of(e)) is not None:
            return of[at]
        call = e.get("scalarFunction")
        name = base_name(self.functions[call["functionReference"]]) if call else None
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
    them where the result leaves one out. A hash among them counts as its own columns."""
    try:
        root = plan["relations"][0]["root"]
        reader = _Reader(function_names(plan))
        named = dict(zip(root["names"], reader.columns(root["input"]), strict=True))
    except (KeyError, IndexError, ValueError, RecursionError):
        return None  # a relation this doesn't read, or a plan too deep
    if name not in named or not reader.is_hash(named[name]):
        return None
    found: list[str] = []

    def find(parts: Sequence[_Column]) -> bool:
        for part in parts:
            out = next((n for n, c in named.items() if c is part and n != name), None)
            if out is not None and not reader.is_hash(part):
                found.append(out)
            elif not part.parts or not find(part.parts):
                return False
        return True

    return tuple(dict.fromkeys(found)) if find(named[name].parts or ()) else ()
