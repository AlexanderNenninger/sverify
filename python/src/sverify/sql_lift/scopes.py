"""Which SELECT a table's name belongs to, for the checks of `sverify.sql_lift.parse`: the
sources of a SELECT, the SELECTs around a name, and the name of an outer table that a column of
a subquery's own tables hides."""

from __future__ import annotations

import itertools
from collections.abc import Collection, Iterator, Mapping
from typing import TYPE_CHECKING, Any

import sqlglot.expressions as sge
from sqlglot.optimizer.annotate_types import annotate_types

from sverify._enums import listed
from sverify.plan_json import SqlUnsupported
from sverify.sql_lift.surface import _normalized, _shown, full_name

if TYPE_CHECKING:
    from sqlglot.schema import MappingSchema

    from sverify.sql_lift.surface import Surface

#: The mark on a table `parse._resolve_tables` pointed at an input: no CTE of the
#: same name captures it (#4329, `WITH t AS (…) SELECT … FROM main.t`).
INPUT = "sverify_input"

#: The mark on a column that the query writes with a name before it: the names that a column
#: could hide, the table's last, and the text. They are `t` for `t.id`, and `main` and `t` for
#: `main.t.id`, whose schema `resolve_schema_names` took off.
_QUALIFIED = "sverify_qualified"


def note_qualified(c: sge.Column) -> None:
    """Mark `c` if it is written `t.id`, before `qualify` writes every column so: a bare name
    never reads a field. One with its schema has its mark (`resolve_schema_names`)."""
    if c.table and not c.db and _QUALIFIED not in c.meta:
        c.meta[_QUALIFIED] = (c.table.lower(),), _shown(c)


def from_items(select: sge.Expr) -> list[sge.Expr]:
    """What `select` reads in its FROM and its joins, in the order of the text."""
    first = select.args.get("from_")
    joins = select.args.get("joins") or []
    return [n.this for n in ([first] if first is not None else []) + joins]


def every_source(select: sge.Expr) -> list[sge.Expr]:
    """The sources with a name in `select`'s own FROM, those of a join in parentheses
    included."""

    def each(node: sge.Expr) -> Iterator[sge.Expr]:
        yield node
        if isinstance(node, sge.Paren | sge.Subquery) and not isinstance(node.this, sge.Query):
            yield from each(node.this)
        for join in node.args.get("joins") or []:
            yield from each(join.this)

    nodes = from_items(select) + (select.args.get("laterals") or [])
    return [n for node in nodes for n in each(node) if n.alias_or_name]


def sources(select: sge.Expr) -> dict[str, sge.Expr]:
    """`every_source` by lower-case name."""
    return {n.alias_or_name.lower(): n for n in every_source(select)}


def selects_around(node: sge.Expr) -> Iterator[sge.Expr]:
    """The SELECTs around `node`, the nearest first. A CTE's body doesn't see the tables of the
    query that defines it."""
    below, above = node, node.parent
    while above is not None:
        if isinstance(above, sge.Select) and not isinstance(below, sge.With):
            yield above
        below, above = above, above.parent


def resolve_schema_names(tree: sge.Expr, tables: Collection[int]) -> None:
    """Take the schema off each column written with one, `main.t.id`, once `t` is the table it
    names. `tables` has the ids of the nodes that read a table and no CTE.

    SQLGlot drops the schema, and read the nearest `t`: in `EXISTS (SELECT 1 FROM old.t WHERE
    old.t.id = cur.t.id)` both sides were `old.t`'s (#7037). The engines look from the nearest
    SELECT outwards; in each, a table without an alias that has the whole name comes before a
    field of a source, `main` with a struct `t` (duckdb-column-with-its-schema). Where they may
    find anything but one table that SQLGlot finds too, the column is refused."""
    for col in list(tree.find_all(sge.Column)):
        if not col.db:
            continue
        name, *above = (_normalized(p) for p in (col.table, col.db, col.catalog) if p)
        around = [
            [(_normalized(n.alias_or_name), n) for n in every_source(s)]
            for s in selects_around(col)
        ]
        named = [(i, n) for i, near in enumerate(around) for own, n in near if own == name]
        if not named:
            continue  # a struct's field, which the lift reads or refuses
        alone = len(named) == 1
        found = [(i, n) for i, n in named if id(n) in tables and _has_path(n, above, loose=alone)]
        if len(found) == 1:
            ((at, _),) = found
            nearer = {own for near in around[:at] for own, _ in near}
            here = [n for i, n in named if i == at]
            if len(here) == 1 and nearer.isdisjoint((name, *above)):
                col.meta[_QUALIFIED] = (above[-1].lower(), col.table.lower()), _shown(col)
                col.set("db", None)
                col.set("catalog", None)
                continue
        raise SqlUnsupported(
            f"{_shown(col)}: sverify can't tell which table this names",
            hint="give each table in FROM an alias and write the column with it, as in "
            f"FROM shop.orders AS o and o.{col.name}",
            construct="NAME RESOLUTION",
        )


def _has_path(source: sge.Expr, above: list[str], *, loose: bool) -> bool:
    """Is `source` a table without an alias, in the schema and the catalog `above`? Its own
    default where it is written without one; a default that the dialect doesn't have, and with
    `loose` any default catalog, may be the one meant."""
    if not isinstance(source, sge.Table) or source.args.get("alias"):
        return False
    catalog, db, _ = full_name(source)
    if loose and not source.catalog:
        catalog = ""
    return all(a == b or not b for a, b in zip(above, (db, catalog), strict=False))


def check_hidden_tables(
    s: Surface, tree: sge.Expr, schemas: Mapping[str, Any], catalog: MappingSchema
) -> None:
    """Refuse `t.id` in a subquery where `t` is a table outside it and a column of the subquery's
    own tables: DuckDB and Spark read the field `id` of a column that has fields, and SQLGlot the
    outer table's column (#6615; duckdb-alias-hidden-by-column). At a column of another type
    DuckDB reads the outer table and Spark raises (`Surface.every_column_hides`). A name with its
    schema, `main.t.id`, is hidden by a column `main`, and in the SQL that Ibis runs, which has
    no schema, by a column `t` (`sql_model._visit_sql_model`). `tree` is qualified."""
    around: dict[int, dict[str, sge.Expr]] = {}
    for col in tree.find_all(sge.Column):
        names, shown = col.meta.get(_QUALIFIED, ((), ""))
        if not names or names[-1] != col.table.lower():
            continue
        inner: list[sge.Expr] = []
        for select in selects_around(col):
            if (own := around.get(id(select))) is None:
                own = around[id(select)] = sources(select)
            if names[-1] in own:
                break
            inner += own.values()
        else:
            continue
        for source, name in itertools.product(inner, names):
            if _hides(source, name, schemas, catalog, s):
                table = col.table
                column = table if name == names[-1] else name
                raise SqlUnsupported(
                    f"{shown} in a subquery may be the column {col.name} of the outer table "
                    f"{table} or the field {col.name} of the column {column} of "
                    f"{source.alias_or_name}, and sverify doesn't choose between them",
                    hint=f"write `outer_{table}.{col.name}` for the outer table's column, with "
                    f"`outer_{table}` as that table's alias",
                    construct="NAME RESOLUTION",
                    sql=shown,
                )


def _hides(
    source: sge.Expr,
    name: str,
    schemas: Mapping[str, Any],
    catalog: MappingSchema,
    s: Surface,
) -> bool:
    """Has `source` a column `name` that `name.id` may read a field of, or in the SQL of `s` any
    column `name`? True where the column's type isn't known."""
    alias = source.args.get("alias")
    renamed = [c.name for c in alias.columns] if isinstance(alias, sge.TableAlias) else []
    query = source.this
    if isinstance(source, sge.Table):
        if source.meta.get(INPUT):
            names = [*renamed, *list(schemas[source.name])[len(renamed) :]]
            types = dict(zip(map(str.lower, names), schemas[source.name].values(), strict=True))
            return name in types and (s.every_column_hides or _fielded(types[name]))
        cte = _cte(source)
        if cte is None or source.find_ancestor(sge.CTE) is cte:
            return True  # A recursive CTE's own name.
        query, own = cte.this, [c.name for c in cte.args["alias"].columns]
        renamed += own[len(renamed) :]
    elif isinstance(query, sge.Subquery):
        query = query.this
    if not isinstance(query, sge.Query):
        return name in map(str.lower, renamed)  # UNNEST, VALUES, a table function
    items = query.selects
    names = [*renamed, *(e.alias_or_name for e in items[len(renamed) :])]
    found = [e for n, e in zip(names, items, strict=False) if n.lower() == name]
    if not found:
        return query.is_star
    if s.every_column_hides:
        return True
    item = found[0].unalias().unnest()
    if isinstance(item, sge.Column):
        for select in selects_around(item):
            if (below := sources(select).get(item.table.lower())) is not None:
                return _hides(below, item.name.lower(), schemas, catalog, s)
        return True
    # SQLGlot types it within the whole query, whose tables it reads: in a copy, since a type
    # left on the query would change how it is read.
    at = next(i for i, node in enumerate(item.root().walk()) if node is item)
    whole = annotate_types(item.root().copy(), schema=catalog, dialect=s.read)
    item = next(itertools.islice(whole.walk(), at, None))
    return item.type is None or item.is_type(
        sge.DType.UNKNOWN,
        sge.DType.NULL,
        sge.DType.STRUCT,
        sge.DType.OBJECT,
        sge.DType.MAP,
        sge.DType.JSON,
        sge.DType.VARIANT,
        sge.DType.UNION,
    )


def _cte(table: sge.Table) -> sge.CTE | None:
    """The CTE that `table` names, the nearest around it. A CTE's body sees the ones before it
    and, for a recursive one, itself."""
    inside: sge.CTE | None = None
    node: sge.Expr | None = table
    while node is not None:
        if isinstance(node, sge.CTE):
            inside = node
        elif (with_ := node.args.get("with_")) is not None:
            seen = with_.expressions
            if inside is not None and inside.parent is with_:
                seen = seen[: inside.index + 1]
            for cte in reversed(seen):
                if cte.alias.lower() == table.name.lower():
                    return cte
        node = node.parent
    return None


def _fielded(dtype: Any) -> bool:
    """May a value of the type have fields or keys that a name reads? So may one of a type
    that the schema only names (`listed`)."""
    return (
        dtype.is_struct()
        or dtype.is_map()
        or dtype.is_json()
        or dtype.is_null()
        or dtype.is_unknown()
        or listed(dtype) is not None
    )
