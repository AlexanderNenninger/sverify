"""The stored rows of a join that a change of its inputs touches, by key.

A join maintained by its delta plans replaces no stored row: a changed row that
finds no partner gives none. So whether the stored rows of its key still are
what the inputs give is asked by the key (#5369, ruling 533)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import ibis.expr.operations as ops
import ibis.expr.types as ir

from sverify._touched import _under


@dataclass(frozen=True)
class Side:
    """One input of a join, and the key its rows are joined on."""

    columns: list[str]
    """The view's columns that hold the key."""
    deltas: list[str]
    """The delta plans of the input's keys: the key's columns, then a weight."""


def joined(query: ir.Table | str) -> bool:
    """Whether a view joins; one written in SQL may."""
    return isinstance(query, str) or bool(query.op().find(ops.JoinChain))


def sides_of(query: ir.Table | str) -> list[Side] | str:
    """Both inputs of each join that the view ends in, or why the stored rows
    of a key can't be told; none for a view without a join."""
    from sverify.engine import NotIncrementalError, delta_plans, plan_json
    from sverify.ibis_substrait.prune import narrowed

    if not joined(query):
        return []
    if isinstance(query, str):
        return "the view is SQL"
    found = _under(query.op(), lambda o: isinstance(o, ops.JoinChain))
    if found is None or len(query.op().find(ops.JoinChain)) > 1:
        return "the join isn't the last one under filters and projections"
    node: Any = found[0]
    # The view's column for each value the join gives.
    held = {v: found[1][n] for n, v in node.values.items() if n in found[1]}
    sides = []
    for link in node.rest:
        keys: dict[Any, list[tuple[ops.Value, str]]] = {}
        for p in link.predicates:
            pair: tuple[Any, ...] = (p.left, p.right) if isinstance(p, ops.Equals) else ()
            rels: list[Any] = [v.relations for v in pair]
            column = next((held[v] for v in pair if v in held), None)
            if column is None or any(len(r) != 1 for r in rels):
                continue
            for v, (rel,) in zip(pair, rels, strict=True):
                keys.setdefault(rel, []).append((v, column))
        if link.table not in keys:
            return "the view doesn't output the join's key"
        for rel, on in keys.items():
            rows = rel.parent.to_expr()
            exprs = {f"k{i}": v.replace({rel: rel.parent}).to_expr() for i, (v, _) in enumerate(on)}
            try:
                plan = plan_json(None, narrowed(rows.select(**exprs)))  # type: ignore[arg-type]
                deltas = delta_plans(plan)
            except NotIncrementalError as e:
                return f"an input of the join has no delta rules ({e})"
            sides.append(Side([c for _, c in on], deltas))
    return sides
