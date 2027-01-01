"""All that keeps sverify from reading a model, not only the first refusal, so a user who
fixes one doesn't need another run to find the next."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

import ibis
import sqlglot as sg
from sverify.errors import UnsupportedError

#: How many refusals of one model are looked for. Each costs another read of the SQL.
LIMIT = 20

#: The types a NULL written for a fragment may have. A refusal that is the same for each of
#: them doesn't come from the type.
_TYPES = ("VARCHAR", "BIGINT", "DOUBLE", "BOOLEAN", "DATE", "TIMESTAMP(6)")

#: The parts of a query that are refused for the aggregate or window that a NULL stands for.
_EMPTIED = ("QUALIFY", "GROUP BY", "HAVING", "ORDER BY")

#: What may stand between a function and its window.
_WRAPPERS = (sg.exp.Filter, sg.exp.IgnoreNulls, sg.exp.RespectNulls, sg.exp.WithinGroup)

#: The key of a NULL's `meta` that says the search wrote it.
_GONE = "gone"

#: The end a fragment has in a refusal where it is cut (`UnsupportedError.sql`).
_CUT = "..."


def blockers(
    e: UnsupportedError,
    sql: str,
    tables: Mapping[str, Any],
    dialect: str,
    read: Callable[[str, Mapping[str, Any]], Any],
) -> list[UnsupportedError]:
    """`e`, the refusal of `sql` over the Ibis `tables`, and the refusals after it: each
    fragment refused becomes a NULL, and `read` goes on to the next.

    A NULL written here may cause a refusal itself, which the user's SQL doesn't have: the sum
    of a NULL, say. So one of no fragment isn't reported. The aggregates and windows over the
    NULLs become NULLs too, and it ends at the next such refusal, so there may be more. One of
    a fragment that reads such a NULL through a column is reported only if it is the same for
    each type of the NULL."""
    found = [e]
    try:
        tree = sg.parse_one(sql, read=dialect)
    except sg.errors.SqlglotError:
        return found
    written = {_text(n, dialect) for n in _values(tree)}
    columns = {c.lower() for t in tables.values() for c in t.columns}
    tables = dict(tables)

    def same(tree: sg.exp.Expr, e: UnsupportedError) -> bool:
        for t in _TYPES:
            try:
                read(_sql(_typed(tree, t), sql, dialect), tables)
            except (UnsupportedError, LookupError, RuntimeError, TypeError, ValueError) as other:
                if str(other) == str(e):
                    continue
            return False
        return True

    for _ in range(LIMIT):
        gone = _widened(tree, columns) if e.sql is None else _replaced(tree, e.sql, dialect)
        if e.sql is not None and e.construct == "COLUMN":  # a `*` reads it too
            name = _parsed(e.sql, dialect)
            if isinstance(name, sg.exp.Column):
                rest = {n: _without(t, name.name) for n, t in tables.items()}
                gone = gone or any(rest[n] is not tables[n] for n in tables)
                tables = rest
        if not gone:
            break
        try:
            read(_sql(tree, sql, dialect), tables)
            break
        except UnsupportedError as after:
            e = after
        except (LookupError, RuntimeError, TypeError, ValueError):
            # The NULLs may leave SQL that no engine would take.
            break
        if e.sql is None or str(e) in map(str, found):
            continue
        if e.construct == "COLUMN" or (
            e.construct not in _EMPTIED
            and any(_matches(e.sql, w, dialect) for w in written)
            and (_known(tree, e.sql, dialect, columns) or same(tree, e))
        ):
            found.append(e)
    return found


def _typed(tree: sg.exp.Expr, type_: str) -> sg.exp.Expr:
    """`tree` with each NULL that the search wrote as one of `type_`."""
    tree = tree.copy()
    for n in list(tree.find_all(sg.exp.Null)):
        if n.meta.get(_GONE):
            n.replace(sg.exp.cast(sg.exp.null(), type_))
    return tree


def _gone() -> sg.exp.Null:
    null = sg.exp.null()
    null.meta[_GONE] = True
    return null


def _unknown(tree: sg.exp.Expr, columns: set[str]) -> Callable[[sg.exp.Expr], bool]:
    """Whether a node of `tree` reads a NULL that the search wrote, itself or through a
    column of a CTE or subquery. A column is identified by its name, so it may say yes for one of
    another relation; `columns` are those of the input tables."""
    ctes = {c.alias.lower() for c in tree.find_all(sg.exp.CTE)}
    names: set[str] = set()

    def through(c: sg.exp.Column) -> bool:
        if c.name.lower() not in names:
            return False
        select = c.find_ancestor(sg.exp.Select)
        if select is None:
            return True
        read = [s.this for s in (select.args.get("from_"), *select.args.get("joins", ())) if s]
        if c.table:
            read = [r for r in read if r.alias_or_name.lower() == c.table.lower()]
        return (
            not read
            or c.name.lower() not in columns
            or any(not isinstance(r, sg.exp.Table) or r.name.lower() in ctes for r in read)
        )

    def unknown(node: sg.exp.Expr) -> bool:
        return any(
            n.meta.get(_GONE) or (isinstance(n, sg.exp.Column) and through(n))
            for n in node.find_all(sg.exp.Null, sg.exp.Column)
        )

    while True:
        new = {a.alias.lower() for a in tree.find_all(sg.exp.Alias) if unknown(a.this)}
        for u in tree.find_all(sg.exp.SetOperation):  # its columns have the left side's names
            sides = zip(u.left.selects, u.right.selects, strict=False)
            new |= {a.alias_or_name.lower() for a, b in sides if unknown(b)}
        for t in tree.find_all(sg.exp.TableAlias):  # `c(a, b)` renames its columns
            if t.columns and t.parent is not None and unknown(t.parent):
                new |= {i.name.lower() for i in t.columns}
        if new <= names:
            return unknown
        names |= new


def _known(tree: sg.exp.Expr, fragment: str, dialect: str, columns: set[str]) -> bool:
    """Whether a node of `tree` that `fragment` shows reads no NULL that the search wrote."""
    unknown = _unknown(tree, columns)
    return any(
        not unknown(n) for n in _values(tree) if _matches(fragment, _text(n, dialect), dialect)
    )


def _widened(tree: sg.exp.Expr, columns: set[str]) -> bool:
    """Write NULL for each aggregate and window of `tree` over a NULL that the search wrote,
    and leave out the keys of an `ORDER BY` that read one; whether there is any."""
    unknown = _unknown(tree, columns)
    over = [_whole(n) for n in tree.find_all(sg.exp.AggFunc, sg.exp.Window) if unknown(n)]
    for n in over:
        _to_null(n)
    keys = [
        k
        for o in tree.find_all(sg.exp.Order)
        if isinstance(o.parent, sg.exp.Query)
        for k in o.expressions
        if unknown(k)
    ]
    for k in keys:
        order = k.parent
        k.pop()
        if order is not None and not order.expressions:
            order.pop()
    return bool(over or keys)


def _whole(n: sg.exp.Expr) -> sg.exp.Expr:
    """`n`, or the window whose function it is: `NULL OVER (…)` is not valid SQL."""
    up = n
    while isinstance(up.parent, _WRAPPERS) and up.arg_key == "this":
        up = up.parent
    return up.parent if isinstance(up.parent, sg.exp.Window) and up.arg_key == "this" else n


def _sql(tree: sg.exp.Expr, query: str, dialect: str) -> str:
    """`tree`, parsed from `query`, as SQL with each function under the name `query` gives it,
    which the refusals show: SQLGlot writes `TO_VARCHAR` as `TO_CHAR`, and `doc:colour` as
    `GET_PATH(doc, 'colour')`."""
    tree = tree.copy()
    for f in reversed(list(tree.find_all(sg.exp.Func))):  # the inner calls first
        start, end = f.meta.get("start"), f.meta.get("end")
        text = f.sql(dialect)
        if start is not None and end is not None:
            text = re.sub(r"^\w+(?=\()", query[start : end + 1], text)
        elif isinstance(f, sg.exp.JSONExtract):
            path = f.expression.sql(dialect).strip("'")
            text = f"{f.this.sql(dialect)}:{path}"
        if f.parent is not None and text != f.sql(dialect):
            f.replace(sg.exp.var(text))
    return tree.sql(dialect)


def _values(tree: sg.exp.Expr) -> list[sg.exp.Expr]:
    """The nodes of `tree` that a NULL may stand for."""
    return [
        n
        for n in tree.find_all(sg.exp.Condition)
        if not isinstance(n, sg.exp.Null | sg.exp.Star)
        and isinstance(n.parent, sg.exp.Expr)
        and not isinstance(n.parent, sg.exp.Dot | sg.exp.Table)
    ]


def _parsed(text: str, dialect: str) -> sg.exp.Expr | None:
    try:
        return sg.parse_one(text, read=dialect)
    except sg.errors.SqlglotError:
        return None


def _text(node: sg.exp.Expr, dialect: str) -> str:
    """`node` as SQL, its columns without their tables and quotes, in lower case: a refusal
    may show the names resolved."""
    node = node.copy()
    for c in node.find_all(sg.exp.Column):
        for part in ("table", "db", "catalog"):
            c.set(part, None)
    for i in node.find_all(sg.exp.Identifier):
        i.set("quoted", False)
    return node.sql(dialect).lower()


def _matches(fragment: str, text: str, dialect: str) -> bool:
    """Whether `fragment`, of a refusal, is the node of `_text` `text`."""
    if not fragment.endswith(_CUT):
        node = _parsed(fragment, dialect)
        return node is not None and _text(node, dialect) == text
    # Cut: by what stands inside the call, since the refusal has the function's name as the
    # query wrote it, and SQLGlot its own.
    want, have = (_bare(t).partition("(")[2] for t in (fragment.removesuffix(_CUT), text))
    return len(want) > 8 and have.startswith(want)


def _bare(text: str) -> str:
    return re.sub(r"\b\w+\.(?=\w)", "", text.replace('"', "")).lower()


def _replaced(tree: sg.exp.Expr, fragment: str, dialect: str) -> bool:
    """Write NULL for each node of `tree` that `fragment` shows; whether there is one."""
    nodes = [n for n in _values(tree) if _matches(fragment, _text(n, dialect), dialect)]
    for n in nodes:
        _to_null(_whole(n))
    return bool(nodes)


def _to_null(n: sg.exp.Expr) -> None:
    null: sg.exp.Expr = _gone()
    if isinstance(n.parent, sg.exp.Select) and n.arg_key == "expressions" and n.output_name:
        null = sg.exp.alias_(null, n.output_name)
    n.replace(null)


def _without(table: Any, column: str) -> Any:
    kept = {c: t for c, t in table.schema().items() if c.lower() != column.lower()}
    if not kept or len(kept) == len(table.columns):
        return table
    return ibis.table(kept, name=table.get_name())
