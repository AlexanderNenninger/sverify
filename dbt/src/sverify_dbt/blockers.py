"""All that keeps sverify from reading a model, not only the first refusal: a user who
fixes one then doesn't find the next one by another run."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

import ibis
import sqlglot as sg
from sverify.errors import UnsupportedError

#: How many refusals of one model are looked for. Each costs another read of the SQL.
LIMIT = 20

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
    fragment refused becomes a NULL, and `read` goes on to the next. It ends at a refusal of
    no fragment, such as one of a join, so there may be more. One that a NULL written here
    causes is left out."""
    found = [e]
    try:
        tree = sg.parse_one(sql, read=dialect)
    except sg.errors.SqlglotError:
        return found
    written = {_text(n, dialect) for n in _values(tree)}
    tables = dict(tables)
    for _ in range(LIMIT):
        if e.sql is None:
            break
        gone = _replaced(tree, e.sql, dialect)
        if e.construct == "COLUMN":  # a `*` reads it too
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
        new = (
            e.sql is None
            or e.construct == "COLUMN"
            or any(_matches(e.sql, w, dialect) for w in written)
        )
        if new and str(e) not in map(str, found):
            found.append(e)
    return found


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
        null: sg.exp.Expr = sg.exp.null()
        if isinstance(n.parent, sg.exp.Select) and n.arg_key == "expressions" and n.output_name:
            null = sg.exp.alias_(null, n.output_name)
        n.replace(null)
    return bool(nodes)


def _without(table: Any, column: str) -> Any:
    kept = {c: t for c, t in table.schema().items() if c.lower() != column.lower()}
    if not kept or len(kept) == len(table.columns):
        return table
    return ibis.table(kept, name=table.get_name())
