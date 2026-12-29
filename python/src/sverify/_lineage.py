"""Which columns of the base tables a query's columns are computed from."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping
from typing import Any

import ibis.expr.operations as ops
import ibis.expr.types as ir

from sverify._plugins import SQL_DIALECT
from sverify.ibis_substrait.relations import SQLModel

_RANK = {"IDENTITY": 0, "TRANSFORMATION": 1, "AGGREGATION": 2}


def _fields(
    value: Any, reductions: list[Any] | None = None, *, floating: bool = False
) -> list[Any]:
    """The `Field`s a value reads, without descending into relations, nor
    into a window's partition and order (which pick the rows, `INDIRECT`).
    The reductions it meets go to `reductions`. With `floating`, only what
    a double is computed from: no condition, count or key."""
    out: list[Any] = []
    seen: set[int] = set()
    stack = [value]
    while stack:
        v = stack.pop()
        if id(v) in seen:
            continue
        seen.add(id(v))
        if floating and isinstance(v, ops.Value) and not v.dtype.is_floating():
            continue
        if isinstance(v, ops.Field):
            out.append(v)
            continue
        if isinstance(v, ops.Relation):
            continue
        if isinstance(v, ops.Reduction) and reductions is not None:
            reductions.append(v)
        if isinstance(v, ops.WindowFunction):
            stack.append(v.func)
            continue
        for a in getattr(v, "__args__", ()):
            if isinstance(a, ops.Node):
                stack.append(a)
            elif isinstance(a, tuple | list):
                stack += [x for x in a if isinstance(x, ops.Node)]
            elif isinstance(a, Mapping):
                stack += [x for x in a.values() if isinstance(x, ops.Node)]
    return out


class Tracer:
    """Which base table columns each column of a relation is computed
    from, and how: `IDENTITY` (copied), `TRANSFORMATION` or `AGGREGATION`."""

    def __init__(self, floating: bool = False) -> None:
        self.memo: dict[tuple[int, str], dict[tuple[str, str], str]] = {}
        self.floating = floating
        """Whether to follow doubles alone, and into steps in SQL."""

    def value(self, v: Any, how: str) -> dict[tuple[str, str], str]:
        out: dict[tuple[str, str], str] = {}
        reductions: list[Any] = []
        fields = _fields(v, reductions, floating=self.floating)
        if reductions:
            how = "AGGREGATION"
        for f in fields:
            for k, sub in self.column(f.rel, f.name).items():
                s = max(sub, how, key=_RANK.__getitem__)
                if k not in out or _RANK[s] > _RANK[out[k]]:
                    out[k] = s
        return out

    def column(self, rel: Any, name: str) -> dict[tuple[str, str], str]:
        key = (id(rel), name)
        if key in self.memo:
            return self.memo[key]
        self.memo[key] = {}
        out: dict[tuple[str, str], str] = {}
        if isinstance(rel, ops.PhysicalTable):
            out = {(rel.name, name): "IDENTITY"}
        elif isinstance(rel, ops.Project | ops.JoinChain) and name in rel.values:
            v = rel.values[name]
            out = self.value(v, "IDENTITY" if isinstance(v, ops.Field) else "TRANSFORMATION")
        elif isinstance(rel, ops.Aggregate):
            if name in rel.groups:
                v = rel.groups[name]
                out = self.value(v, "IDENTITY" if isinstance(v, ops.Field) else "TRANSFORMATION")
            elif name in rel.metrics:
                out = self.value(rel.metrics[name], "AGGREGATION")
        elif self.floating and isinstance(rel, SQLModel):
            inputs = dict(zip(rel.names, rel.inputs, strict=True))
            tables = {n: tuple(r.schema) for n, r in inputs.items()}
            for n, c in _in_sql(rel.query, name, tables, rel.dialect):
                out |= self.column(inputs[n], c)
        elif isinstance(rel, ops.Set):
            out = dict(self.column(rel.left, name))
            for k, s in self.column(rel.right, name).items():
                if k not in out or _RANK[s] > _RANK[out[k]]:
                    out[k] = s
        elif (parent := getattr(rel, "parent", None)) is not None:
            out = self.column(parent, name)
        self.memo[key] = out
        return out

    def dataset(self, root: Any) -> dict[tuple[str, str], set[str]]:
        """The base columns that decide which rows there are: filters,
        join keys, groups, sort keys and window partitions."""
        out: dict[tuple[str, str], set[str]] = {}

        def add(values: Iterable[Any], sub: str) -> None:
            for v in values:
                for k in self.value(v, "IDENTITY"):
                    out.setdefault(k, set()).add(sub)

        for rel in root.find(ops.Relation):
            if isinstance(rel, ops.Filter):
                add(rel.predicates, "FILTER")
            elif isinstance(rel, ops.JoinChain):
                for link in rel.rest:
                    add(link.predicates, "JOIN")
            elif isinstance(rel, ops.Aggregate):
                add(rel.groups.values(), "GROUP_BY")
            elif isinstance(rel, ops.Sort):
                add(rel.keys, "SORT")
        for w in root.find(ops.WindowFunction):
            add([*w.group_by, *w.order_by], "WINDOW")
        return out


def _computed(rel: Any, name: str) -> Any:
    """What gives the column `name` of `rel`: the base table that holds it, or the expression
    that computes it, past the steps that hand it on. None where that isn't known."""
    while not isinstance(rel, ops.PhysicalTable):
        if isinstance(rel, ops.Project | ops.JoinChain):
            value = rel.values.get(name)
            if not isinstance(value, ops.Field):
                return value
            rel, name = value.rel, value.name
        elif isinstance(rel, ops.Aggregate):
            return rel.metrics.get(name)
        elif isinstance(rel, ops.Filter | ops.Sort | ops.Limit | ops.JoinReference):
            rel = rel.parent
        else:
            return None
    return rel


def sums_stored(query: ir.Table, column: str) -> bool:
    """Whether `column` of `query` is an aggregate of doubles as base tables hold them, so
    that no engine rounds a value before it is added up."""
    how = _computed(query.op(), column)
    if not isinstance(how, ops.Reduction):
        return False
    doubles = [a for a in how.args if isinstance(a, ops.Value) and a.dtype.is_floating()]
    return bool(doubles) and all(
        isinstance(a, ops.Field) and isinstance(_computed(a.rel, a.name), ops.PhysicalTable)
        for a in doubles
    )


def doubles_of(
    query: ir.Table | str, column: str, tables: Mapping[str, Collection[str]]
) -> set[tuple[str, str]]:
    """The columns of the base `tables` (each with its columns) whose doubles
    `query` computes the double `column` from, as table and column. A column
    that only a condition, a count or a key reads isn't among them. Empty where
    SQLGlot can't trace a query in SQL."""
    if isinstance(query, str):
        return _in_sql(query, column, tables)
    found = Tracer(floating=True).column(query.op(), column)
    return {(t, c) for t, c in found if c in tables.get(t, ())}


def _in_sql(
    sql: str, column: str, tables: Mapping[str, Collection[str]], dialect: str | None = None
) -> set[tuple[str, str]]:
    """`doubles_of` for a query in SQL."""
    import sqlglot
    import sqlglot.expressions as exp

    from sverify.sql_lift.surface import leaf_column, traced

    def value(node: exp.Expression) -> exp.Expression:
        if isinstance(node, exp.Predicate):
            return exp.true()
        return exp.Literal.number(1) if isinstance(node, exp.Count) else node

    dialect = dialect or SQL_DIALECT
    names = {(t.lower(), c.lower()): (t, c) for t, cs in tables.items() for c in cs}
    schema = {t: dict.fromkeys(cs, "DOUBLE") for t, cs in tables.items()}
    try:
        tree = sqlglot.parse_one(sql, dialect=dialect)
        tree = tree.transform(lambda n: n.this if isinstance(n, exp.Window) else n)
        root = traced(column, tree.transform(value), schema, dialect)
        ends = [n for n in root.walk() if not n.downstream and isinstance(n.source, exp.Table)]
        read = {(n.source.name.lower(), leaf_column(n).lower()) for n in ends}
    except Exception:  # noqa: BLE001 - no lineage, no columns
        return set()
    return {names[c] for c in read if c in names}


def same_table(was: str, now: str) -> bool:
    """Whether two ids (`_TableSource._table_id`) are of one table read by one
    `where`: they differ at most in the field ids an Iceberg id adds."""

    def bare(table_id: str) -> str:
        head, fields, rest = table_id.partition(" fields ")
        if not fields or " " in head:  # none, or the word is in the `where`
            return table_id
        return head + rest[json.JSONDecoder().raw_decode(rest)[1] :]

    return bare(was) == bare(now)


RECREATED = "a source table was dropped and created again"
"""Why a state is set aside whose source is another table than it was (#516)."""

FIELDS_MOVED = "a column name of a source table stands for another field"
"""Why a state is set aside whose source is the table it was, with a column
dropped and added again, or renamed onto another (#5732)."""


def table_changed(was: str, now: str | None) -> str | None:
    """Why a source of a stored state is another table now (ids as
    `_TableSource._table_id` gives them), or None where it is the table it was."""
    if now is None or not same_table(was, now):
        return RECREATED
    return FIELDS_MOVED if now != was else None


def table_ids(
    sources: Mapping[str, Any], read: Mapping[str, str], versions: Mapping[str, int]
) -> dict[str, str]:
    """The id of every table source in `sources` that has one
    (`_TableSource._table_id`), at the versions `versions`; `read` holds the ids
    the pipeline read."""
    out: dict[str, str] = {}
    for t, n in versions.items():
        src = sources.get(t)
        if not (hasattr(src, "_table_id") and hasattr(src, "_named")):
            continue
        # The id the pipeline read, not the one this object remembers last: another
        # node over it may have read the table created again since (#5729).
        table_id = src._named(read[t]) if t in read else src._table_id(n)
        if table_id is not None:
            out[t] = table_id
    return out
