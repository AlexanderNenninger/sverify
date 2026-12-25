"""What a view needs of the rows that a source no longer has.

A node that resumes from its sink goes on without rows that left a source since,
as long as its stored rows carry what they held. Where they can't, `refused`
says why: a source of files knows that a file it read is gone (ruling 548,
amendment C). It reads the written plan, so a view in SQL is covered too."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from typing import Any

from sverify._plan_read import function_names, objects

#: A group's next value of these comes from its last one and the new rows.
_CARRIED = {"sum", "sum0", "count", "min", "max", "bool_and", "bool_or", "bit_and", "bit_or"}
#: Of these, the ones that a second row of the same value leaves as it is, or
#: that count values.
_OF_DISTINCT = {"count", "min", "max"}
#: The joins that output columns of the left input only, and of the right one.
_LEFT_ONLY = ("LEFT_SEMI", "LEFT_ANTI")
_RIGHT_ONLY = ("RIGHT_SEMI", "RIGHT_ANTI")

type Tables = frozenset[str]


@dataclass(frozen=True)
class _Column:
    """An output column of a relation."""

    results: frozenset[int] = frozenset()
    """The aggregates, windows and limits whose results it is computed from."""
    is_: frozenset[int] = frozenset()
    """The measures and group keys that it holds as they are."""


@dataclass(frozen=True)
class _Rel:
    columns: list[_Column]
    tables: Tables
    distinct: bool = False
    """Its rows are the groups or distinct rows of others."""
    limited: frozenset[int] = frozenset()
    """The limits under it: which rows it has is a result too."""


@dataclass
class Needs:
    """Where a view needs rows of its sources that its own rows don't carry."""

    joins: list[tuple[Tables, Tables]] = field(default_factory=list)
    """The tables of the two inputs of each join."""
    hidden: list[Tables] = field(default_factory=list)
    """The tables under each aggregate, window or limit whose result decides
    which rows the view has, or goes into another aggregate: a group that isn't
    stored may be new, or one that was left out."""
    measures: list[Tables] = field(default_factory=list)
    """The tables under each measure that its stored value doesn't carry on."""
    extremes: list[Tables] = field(default_factory=list)
    """The tables under each result that a deleted row brings others into: the
    next value of a `MIN`, a row of a `DISTINCT` or of a top-N."""
    outer: bool = False
    """Whether a join can give a row for the lack of a partner, or give a row
    once whatever the number of its partners."""

    def refused(
        self, gone: Collection[str], changed: Collection[str], deleting: Collection[str]
    ) -> str | None:
        """Why a batch of `changed` tables, some `deleting` rows, needs rows of
        the tables in `gone`; None where only a measure may (`measured`)."""

        def meet(tables: Tables, batch: Collection[str] = changed) -> bool:
            return not tables.isdisjoint(gone) and not tables.isdisjoint(batch)

        for a, b in self.joins:
            for lost, new in ((a, b), (b, a)):
                if not lost.isdisjoint(gone) and not new.isdisjoint(changed):
                    return (
                        f"a join needs the rows of {_names(lost & set(gone))} that the new rows "
                        f"of {_names(new & set(changed))} belong to"
                    )
        if any(map(meet, self.hidden)):
            return (
                "a filter, a limit or another aggregate reads the result of an aggregate or a "
                "window, so a group that isn't stored may have rows in them"
            )
        if any(meet(t, deleting) for t in self.extremes):
            return "rows were deleted, and what takes their place may have been in them"
        return None

    def measured(self, gone: Collection[str], changed: Collection[str]) -> bool:
        """Whether the new rows of a stored group change a measure that needs
        every row of the group."""
        return any(not t.isdisjoint(gone) and not t.isdisjoint(changed) for t in self.measures)


def _names(tables: Iterable[str]) -> str:
    return ", ".join(sorted(tables))


class _Reader:
    """Walks a plan's relations. What it can't read needs everything: it
    raises `KeyError`, and `needs_of` answers for the whole plan."""

    def __init__(self, plan: dict[str, Any]) -> None:
        self.names = function_names(plan)
        self.out = Needs()
        self.under: dict[int, Tables] = {}
        """The tables under each aggregate, window and limit."""
        self.measures: dict[int, tuple[bool, list[int]]] = {}
        """Each measure, whether its value carries on, and its group's keys."""
        self.n = 0

    def new(self, tables: Tables) -> int:
        self.n += 1
        self.under[self.n] = tables
        return self.n

    def hide(self, results: Iterable[int]) -> None:
        self.out.hidden += [self.under[r] for r in results]

    def value(self, expr: Any, rel: _Rel) -> frozenset[int]:
        """The results that `expr` over the rows of `rel` is computed from."""
        found: frozenset[int] = frozenset()
        if isinstance(expr, list):
            return found.union(*(self.value(e, rel) for e in expr))
        if not isinstance(expr, dict):
            return found
        if "subquery" in expr:
            return self.subquery(expr["subquery"], rel)
        if "selection" in expr:
            ref = expr["selection"]
            if "expression" in ref:
                return self.value(ref["expression"], rel)
            if "rootReference" not in ref:  # of an outer query
                raise KeyError("rootReference")
            return rel.columns[ref["directReference"]["structField"].get("field", 0)].results
        if "windowFunction" in expr:
            read = self.value(list(expr["windowFunction"].values()), rel)
            return read | {self.new(rel.tables)}
        return found.union(*(self.value(e, rel) for e in expr.values()))

    def subquery(self, sub: dict[str, Any], rel: _Rel) -> frozenset[int]:
        if "scalar" in sub:
            inner = self.rel(sub["scalar"]["input"])
            return inner.limited.union(*(c.results for c in inner.columns))
        if "inPredicate" in sub:
            inner = self.rel(sub["inPredicate"]["haystack"])
            read = self.value(sub["inPredicate"]["needles"], rel)
        else:
            inner, read = self.rel(sub["setPredicate"]["tuples"]), frozenset()
        self.out.joins.append((rel.tables, inner.tables))
        self.out.outer = True
        return read.union(inner.limited, *(c.results for c in inner.columns))

    def held(self, expr: Any, rel: _Rel) -> _Column:
        """The column that `expr` gives: `rel`'s own where it only names one."""
        ref = expr.get("selection", {})
        if "rootReference" in ref and "child" not in ref["directReference"]["structField"]:
            return rel.columns[ref["directReference"]["structField"].get("field", 0)]
        return _Column(self.value(expr, rel))

    def rel(self, node: dict[str, Any]) -> _Rel:
        ((kind, r),) = node.items()
        found = getattr(self, f"{kind}_rel", None)
        if found is None:
            raise KeyError(kind)
        rel: _Rel = found(r)
        emit = r.get("common", {}).get("emit")
        if emit is not None:
            columns = [rel.columns[i] for i in emit.get("outputMapping", [])]
            rel = _Rel(columns, rel.tables, rel.distinct, rel.limited)
        return rel

    def read_rel(self, r: dict[str, Any]) -> _Rel:
        if {"filter", "bestEffortFilter", "projection"} & r.keys():
            raise KeyError("read")
        names = r.get("namedTable", {}).get("names", [])
        width = len(r["baseSchema"]["struct"].get("types", []))
        return _Rel([_Column()] * width, frozenset(names[-1:]))

    def filter_rel(self, r: dict[str, Any]) -> _Rel:
        rel = self.rel(r["input"])
        self.hide(self.value(r["condition"], rel) | rel.limited)
        return rel

    def project_rel(self, r: dict[str, Any]) -> _Rel:
        rel = self.rel(r["input"])
        more = [self.held(e, rel) for e in r.get("expressions", [])]
        return _Rel(rel.columns + more, rel.tables, rel.distinct, rel.limited)

    def sort_rel(self, r: dict[str, Any]) -> _Rel:
        return self.rel(r["input"])

    def fetch_rel(self, r: dict[str, Any]) -> _Rel:
        below = r["input"].get("sort", {})
        rel = self.rel(r["input"])
        # The rows are the first by the sort: a result among its keys decides.
        self.hide(self.value(below.get("sorts", []), rel) | rel.limited)
        self.out.extremes.append(rel.tables)
        offset = r.get("offsetExpr", {}).get("literal", {"i64": r.get("offset", 0)})
        if any(int(v) for v in offset.values()):
            self.out.hidden.append(rel.tables)
        return _Rel(rel.columns, rel.tables, rel.distinct, frozenset({self.new(rel.tables)}))

    def join_rel(self, r: dict[str, Any]) -> _Rel:
        left, right = self.rel(r["left"]), self.rel(r["right"])
        both = _Rel(left.columns + right.columns, left.tables | right.tables)
        on = [r.get("expression"), r.get("postJoinFilter")]
        self.hide(self.value(on, both) | left.limited | right.limited)
        self.out.joins.append((left.tables, right.tables))
        kind = r.get("type", "JOIN_TYPE_INNER").removeprefix("JOIN_TYPE_")
        self.out.outer |= kind != "INNER"
        columns = both.columns
        if kind in _LEFT_ONLY:
            columns = left.columns
        elif kind in _RIGHT_ONLY:
            columns = right.columns
        elif kind not in ("INNER", "LEFT", "RIGHT", "OUTER"):
            raise KeyError(kind)
        return _Rel(columns, both.tables, left.distinct or right.distinct)

    def cross_rel(self, r: dict[str, Any]) -> _Rel:
        return self.join_rel(r)

    def set_rel(self, r: dict[str, Any]) -> _Rel:
        rels = [self.rel(i) for i in r["inputs"]]
        tables = frozenset[str]().union(*(i.tables for i in rels))
        columns = [
            _Column(
                frozenset[int]().union(*(c.results for c in cs)),
                frozenset[int]().union(*(c.is_ for c in cs)),
            )
            for cs in zip(*(i.columns for i in rels), strict=True)
        ]
        limited = frozenset[int]().union(*(i.limited for i in rels))
        op = r["op"]
        if op != "SET_OP_UNION_ALL":
            self.hide(limited.union(*(c.results for c in columns)))
            self.out.extremes.append(tables)
        if not op.startswith("SET_OP_UNION"):
            self.out.outer = True
            self.out.joins += [
                (a.tables, b.tables) for i, a in enumerate(rels) for b in rels[i + 1 :]
            ]
        distinct = op != "SET_OP_UNION_ALL" or any(i.distinct for i in rels)
        return _Rel(columns, tables, distinct, limited)

    def aggregate_rel(self, r: dict[str, Any]) -> _Rel:
        rel = self.rel(r["input"])
        by, measures = r.get("groupingExpressions", []), r.get("measures", [])
        if len(sets := r.get("groupings", [])) > 1 or any("groupingExpressions" in g for g in sets):
            raise KeyError("groupings")
        # What it reads of another result isn't in its own rows.
        self.hide(self.value([by, measures], rel) | rel.limited)
        keys = [self.new(rel.tables) for _ in by]
        columns = [_Column(is_=frozenset({k})) for k in keys]
        if not measures:
            self.out.extremes.append(rel.tables)
        for m in measures:
            name = self.names[m["measure"]["functionReference"]].partition(":")[0]
            twice = m["measure"].get("invocation") == "AGGREGATION_INVOCATION_DISTINCT"
            carried = name in (_OF_DISTINCT if twice or rel.distinct else _CARRIED)
            if name in ("min", "max") or twice or rel.distinct:
                self.out.extremes.append(rel.tables)
            result = self.new(rel.tables)
            self.measures[result] = carried, keys
            columns.append(_Column(frozenset({result}), frozenset({result})))
        return _Rel(columns, rel.tables, distinct=True)

    def finish(self, rel: _Rel) -> Needs:
        """Each measure that the view's columns use carries on only if they
        hold it as it is, with its group's keys to find it by."""
        held = frozenset[int]().union(*(c.is_ for c in rel.columns))
        for result in frozenset[int]().union(*(c.results for c in rel.columns)):
            if result in self.measures:
                carried, keys = self.measures[result]
                if not carried or not held.issuperset([result, *keys]):
                    self.out.measures.append(self.under[result])
        return self.out


def needs_of(plan: str) -> Needs:
    """What the view of the written `plan` needs. One it can't read whole
    needs every row of every table."""
    parsed = json.loads(plan)
    reader = _Reader(parsed)
    try:
        return reader.finish(reader.rel(parsed["relations"][0]["root"]["input"]))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        names = [o["namedTable"]["names"][-1] for o in objects(parsed) if "namedTable" in o]
        return Needs(hidden=[frozenset(names)], outer=True)
