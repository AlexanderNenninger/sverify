"""Snowflake's SQL to Substrait plans, through sverify's lift (#3262).

`snowflake_sql` is Snowflake's `Surface`: the lift reads the text with SQLGlot's
`snowflake` dialect and takes every rule of the dialect from here. `RULES` lists the
constructs it reads, each with the id of the entry that states what Snowflake
computes for it. Every other construct is refused by name, and so is a listed one at
types `values` doesn't admit.

Where Snowflake reads a text otherwise than SQLGlot or the shared lift do, the text is
refused (`_check_ctes`, `_check_coalesce`) or translated (`_bind_aliases`,
`_mark_window_keys`, `_compare_cases`, `TRANSLATIONS`). A number is the
decimal it is, an integer type a `NUMBER(38,0)`.
"""

from __future__ import annotations

import dataclasses
import functools
import re
from collections.abc import Iterator, Mapping, Sequence
from decimal import Decimal
from typing import Any

import ibis
import ibis.expr.datatypes as dt
import sqlglot
import sqlglot.expressions as sge

from sverify.engines import Lifted
from sverify.sql_lift import (
    IS_PREDICATES,
    OVER,
    E,
    Profile,
    SqlUnsupported,
    Surface,
    lift,
    literal,
    parse_schemas,
    read_once,
)
from sverify.sql_lift import RULES as SHARED
from sverify_snowflake import SnowflakeType

__all__ = ["RULES", "lift_snowflake", "snowflake_sql"]

#: The issue a refusal of a construct the lift doesn't read yet names.
ISSUE = 3262

#: The most digits a `NUMBER` has.
MAX_DIGITS = 38


#: The constructs the lift reads in Snowflake's SQL, by SQLGlot node class, each with
#: the id of the entry that states what Snowflake computes for it.
RULES: Mapping[str, str] = {
    # Relations
    "Subquery": "sf-ev-053",
    "Exists": "sf-ev-053",
    "Where": "sf-ev-053",
    "Having": "sf-ev-056",
    "Group": "sf-ev-056",
    "Join": "sf-ev-054",
    "Order": "sf-ev-032",
    "Ordered": "sf-ev-032",
    "Limit": "sf-ev-038",
    "Distinct": "sf-ev-047",
    "Union": "sf-ev-055",
    "Intersect": "sf-ev-055",
    "Except": "sf-ev-047",
    # `QUALIFY` over `ROW_NUMBER` (`_check_windows`)
    "Qualify": "sf-ev-051",
    "Window": "sf-ev-051",
    "RowNumber": "sf-ev-035",
    # Values
    "Literal": "sf-ev-058",
    "Null": "sf-ev-052",
    "Boolean": "sf-ev-053",
    "Neg": "sf-ev-019",
    # Logic and comparisons
    "And": "sf-ev-053",
    "Or": "sf-ev-053",
    "Not": "sf-ev-053",
    "In": "sf-ev-053",
    "Between": "sf-ev-053",
    "Is": "sf-ev-053",
    "EQ": "sf-ev-053",
    "NEQ": "sf-ev-053",
    "LT": "sf-ev-053",
    "LTE": "sf-ev-053",
    "GT": "sf-ev-053",
    "GTE": "sf-ev-053",
    # `IFF` and `ZEROIFNULL` are SQLGlot's `If`, `NVL` and `IFNULL` its `Coalesce`
    "Case": "sf-ev-052",
    "If": "sf-ev-052",
    "Coalesce": "sf-ev-052",
    "Nullif": "sf-ev-052",
    "Cast": "sf-ev-057",
    "DPipe": "sf-ev-006",
    # Aggregates
    "Count": "sf-ev-056",
    "Min": "sf-ev-056",
    "Max": "sf-ev-056",
    "Sum": "sf-ev-043",
}

#: The node classes with no meaning of their own.
SYNTAX = frozenset(
    {
        *("Select", "From", "Table", "TableAlias", "Alias", "Identifier", "Column", "Star"),
        *("Paren", "With", "CTE", "DataType", "DataTypeParam"),
    }
)

#: The predicates that bind looser than a comparison, which SQLGlot binds tighter:
#: written beside one without parentheses, they are refused.
LOOSE = IS_PREDICATES | {"In", "Between", "Like", "ILike", "RegexpLike"}

_EQUALITY = (sge.EQ, sge.NEQ)
_ORDER = (sge.LT, sge.LTE, sge.GT, sge.GTE)
_COMPARED = frozenset({"EQ", "NEQ", "LT", "LTE", "GT", "GTE", "In", "Between", "Nullif"})


def _sql(node: Any) -> str:
    return node.sql(dialect="snowflake")


def _refuse(what: str, hint: str, construct: str) -> SqlUnsupported:
    return SqlUnsupported(what, hint=hint, issue=ISSUE, construct=construct)


# -- names --------------------------------------------------------------------


def _name(identifier: Any) -> str:
    """An identifier as Snowflake resolves it: a quoted one as written, an unquoted one
    in upper case."""
    if isinstance(identifier, sge.Identifier) and identifier.quoted:
        return identifier.name
    return (identifier if isinstance(identifier, str) else identifier.name).upper()


def _check_case(tree: Any) -> Any:
    """Refuse two names that differ only in case, `"id"` beside `id`: they are two
    names to Snowflake, and the lift holds each in upper case."""
    schemas = parse_schemas()
    for table, schema in schemas.items():
        seen: dict[str, str] = {}
        for c in schema:
            if (other := seen.setdefault(c.upper(), c)) != c:
                raise _refuse(
                    f"the columns {other} and {c} of {table} differ only in case",
                    "rename one of them",
                    "COLUMN",
                )
    known = {_name(i) for i in tree.find_all(sge.Identifier) if not i.quoted}
    known |= {c.upper() for schema in schemas.values() for c in schema}
    known |= {t.upper() for t in schemas}
    quoted = {i.name for i in tree.find_all(sge.Identifier) if i.quoted}
    for name in sorted(quoted):
        folded = name.upper()
        if name != folded and (folded in known or folded in quoted):
            raise _refuse(
                f'the quoted name "{name}" and the name {folded} differ only in case, '
                "and are two names in Snowflake",
                f'write "{folded}" if the upper-case one is meant',
                "IDENTIFIER",
            )
    return tree


def _check_ctes(tree: Any) -> Any:
    """Refuse a CTE inside a query whose WITH, or one around it, defines the same name:
    Snowflake reads the outer one there, where the standard and SQLGlot read the inner
    one. Refuse a CTE that reads a table of its own name."""
    for with_ in tree.find_all(sge.With):
        if with_.args.get("recursive"):
            raise _refuse("WITH RECURSIVE is not read yet", "write the steps out", "WITH")
        outer: set[str] = set()
        up = with_.parent.parent if with_.parent is not None else None
        while up is not None:
            around = up.args.get("with_")
            if isinstance(around, sge.With) and around is not with_:
                outer |= {_name(c.args["alias"].this) for c in around.expressions}
            up = up.parent
        for cte in with_.expressions:
            name = _name(cte.args["alias"].this)
            if name in outer:
                raise _refuse(
                    f"the CTE {name} is defined inside a query that already has a CTE {name}: "
                    "Snowflake reads the outer one, the SQL standard the inner one",
                    "give the inner CTE another name",
                    "WITH",
                )
            for t in cte.this.find_all(sge.Table):
                bare = isinstance(t.this, sge.Identifier) and not t.args.get("db")
                if bare and _name(t.this) == name:
                    raise _refuse(
                        f"the CTE {name} reads {name}, the CTE itself or a table",
                        "give the CTE another name, or qualify the table with its schema",
                        "WITH",
                    )
    return tree


def _own(select: Any, node: Any, kind: type) -> list[Any]:
    """The `kind` nodes in `node` that belong to `select`, not to a query inside it."""
    return [n for n in node.find_all(kind) if n.find_ancestor(sge.Select) is select]


def _with_around(node: Any, name: str) -> Any:
    """The CTE `name` that the table `node` reads, or None where the name is a table's."""
    own, up = node.find_ancestor(sge.CTE), node
    while up is not None:
        with_ = up.args.get("with_")
        for cte in with_.expressions if isinstance(with_, sge.With) else ():
            if cte is not own and _name(cte.args["alias"].this) == name:
                return cte
        up = up.parent
    return None


def _reads(node: Any, table: str) -> bool:
    """Whether `node`, no CTE's name, may be the listed `table`: they agree as far as both
    are qualified."""
    parts = [_name(node.args[k]) for k in ("catalog", "db", "this") if node.args.get(k)]
    listed = table.upper().split(".")
    n = min(len(listed), len(parts))
    return listed[-n:] == parts[-n:]


def _outputs(query: Any, seen: frozenset[int] = frozenset()) -> set[str] | None:
    """The names of `query`'s output columns, or None where they can't be told."""
    while isinstance(query, sge.Subquery | sge.SetOperation):
        query = query.this
    if not isinstance(query, sge.Select):
        return None
    out: set[str] = set()
    for e in query.expressions:
        star = e.this if isinstance(e, sge.Column) else e
        if not isinstance(star, sge.Star):
            out.add(_name(e.args["alias"]) if isinstance(e, sge.Alias) else _name(e.alias_or_name))
            continue
        names = _inputs(query, seen)
        if names is None:
            return None
        gone = {
            _name(c.this if isinstance(c, sge.Column) else c)
            for c in star.args.get("except_") or ()
        }
        for r in star.args.get("rename") or ():
            gone.add(_name(r.this.this if isinstance(r.this, sge.Column) else r.this))
            out.add(_name(r.args["alias"]))
        out |= names - gone
    return out


def _sources(select: Any, seen: frozenset[int] = frozenset()) -> list[tuple[Any, set[str]]] | None:
    """The name of each source of `select`, an identifier, with the names of its columns,
    or None where one's can't be told."""
    from_ = select.args.get("from_")
    sources = [from_.this] if from_ is not None else []
    sources += [j.this for j in select.args.get("joins") or ()]
    out: list[tuple[Any, set[str]]] = []
    for source in sources:
        found: set[str] | None = None
        if listed := source.alias_column_names:
            found = {c.upper() for c in listed}
        elif isinstance(source, sge.Subquery):
            found = _outputs(source, seen)
        elif isinstance(source, sge.Table) and isinstance(source.this, sge.Identifier):
            name = _name(source.this)
            cte = None if source.args.get("db") else _with_around(source, name)
            if cte is None:
                listed = [schema for t, schema in parse_schemas().items() if _reads(source, t)]
                found = {c.upper() for c in listed[0]} if len(listed) == 1 else None
            elif id(cte) not in seen:
                named = {c.upper() for c in cte.alias_column_names}
                found = named or _outputs(cte.this, seen | {id(cte)})
        if found is None:
            return None
        alias = source.args.get("alias")
        out.append((alias.this if alias is not None else source.this, found))
    return out


def _inputs(select: Any, seen: frozenset[int] = frozenset()) -> set[str] | None:
    """The names of the columns `select`'s sources have, or None where one's can't be
    told."""
    sources = _sources(select, seen)
    return None if sources is None else set().union(*(names for _, names in sources))


def _around(select: Any) -> Iterator[Any]:
    """The queries around `select` whose columns it may read: not the one it is a source
    or a CTE of."""
    node, source_of = select, None
    while (up := node.parent) is not None:
        if isinstance(up, sge.With) or (
            isinstance(up, sge.From | sge.Join) and node.arg_key == "this"
        ):
            source_of = up.parent
        if isinstance(up, sge.Select) and up is not source_of:
            yield up
        node = up


def _outside(select: Any, name: str) -> bool:
    """Whether `name` may be a column or an alias of a query around `select`."""
    for outer in _around(select):
        names = _inputs(outer)
        aliases = {_name(e.args["alias"]) for e in outer.expressions if isinstance(e, sge.Alias)}
        if names is None or name in names | aliases:
            return True
    return False


def _bind_aliases(tree: Any) -> Any:
    """Bind a name that is an output alias and an input column too, where it is written
    without its table: in WHERE, GROUP BY, HAVING, QUALIFY, a window and the select list
    Snowflake takes the column, where SQLGlot takes the alias. The column gets its table
    where one source alone has it; else, and in an expression of ORDER BY, the name is
    refused. An ORDER BY key that is the name alone is the alias to both. In a subquery,
    an alias that is a name of the query around it is refused too."""
    for select in tree.find_all(sge.Select):
        renamed = {
            _name(e.args["alias"]): e
            for e in select.expressions
            if isinstance(e, sge.Alias)
            and not (
                isinstance(e.this, sge.Column) and _name(e.this.this) == _name(e.args["alias"])
            )
        }
        if not renamed:
            continue
        sources = _sources(select)
        merged = any(
            j.args.get("using") or (j.method or "").upper() == "NATURAL"
            for j in select.args.get("joins") or ()
        )
        order = select.args.get("order")
        keys = [o.this for o in (order.expressions if order is not None else ())]
        parts = list(select.expressions)
        parts += [p for k in ("where", "group", "having", "qualify") if (p := select.args.get(k))]
        parts += [k for k in keys if not (isinstance(k, sge.Column) and not k.table)]
        for part in parts:
            for col in _own(select, part, sge.Column):
                name = _name(col.this)
                if col.table or name not in renamed or part is renamed[name]:
                    continue  # an alias doesn't read itself: `abs(x) AS x`
                having = None if sources is None else [a for a, names in sources if name in names]
                if having == []:
                    if _outside(select, name):
                        raise _refuse(
                            f"{name} in {_sql(part)} is an alias of the subquery and a name of "
                            "the query around it, and which one is meant is not read yet",
                            "give the alias another name",
                            "ALIAS",
                        )
                    continue  # only the alias can be meant
                bound = having is not None and len(having) == 1 and not merged and part not in keys
                if bound and isinstance(having[0], sge.Identifier):
                    col.set("table", having[0].copy())
                    continue
                raise _refuse(
                    f"{name} in {_sql(part)} is an output alias and, as far as the lift can "
                    "tell, an input column too",
                    "qualify the column with its table, or give the alias another name",
                    "ALIAS",
                )
    return tree


# -- constructs ---------------------------------------------------------------

#: What an argument of `COALESCE` after the first may hold: it can't raise.
_NEVER_RAISES = (
    *(sge.Column, sge.Identifier, sge.Literal, sge.Null, sge.Boolean, sge.Paren),
    *(sge.Coalesce, sge.DataType, sge.Neg, sge.DPipe),
)


def _check_coalesce(tree: Any) -> Any:
    """Refuse a `COALESCE`, `NVL` or `IFNULL` with an argument after the first that may
    raise: Snowflake evaluates it where an earlier one has a value, so `COALESCE(x, 1 / y)`
    raises for `y = 0` whatever `x` is. A `CAST` to text never raises. Refuse one of a
    single argument, which Snowflake rejects."""
    for node in tree.find_all(sge.Coalesce):
        if not node.expressions:
            raise _refuse(
                f"{_sql(node)} has one argument, which Snowflake rejects",
                "write the argument alone",
                "COALESCE",
            )
        for arg in node.expressions:
            for n in arg.walk():
                text = isinstance(n, sge.Cast) and not n.args.get("safe") and _is_text(n.to)
                if not (text or isinstance(n, _NEVER_RAISES)):
                    raise _refuse(
                        f"{_sql(node)}: Snowflake evaluates {_sql(arg)} also where an earlier "
                        "argument has a value, and it may raise there",
                        "write CASE WHEN x IS NOT NULL THEN x ELSE … END, which evaluates only "
                        "the branch it takes",
                        "COALESCE",
                    )
    return tree


def _is_text(t: Any) -> bool:
    """Whether `t` is text of any length: `VARCHAR`, `STRING` or `TEXT` with no length."""
    return t.is_type("varchar", "text") and not t.expressions


def _check_windows(tree: Any) -> Any:
    """Read `ROW_NUMBER() OVER (… ORDER BY …)` only, and `QUALIFY` only beside a window
    function, without which Snowflake rejects both."""
    for w in tree.find_all(sge.Window):
        if not isinstance(w.this, sge.RowNumber):
            raise _refuse(
                f"{_sql(w.this)} over a window is not read in Snowflake SQL yet",
                "compute it in Ibis",
                "WINDOW",
            )
        if w.args.get("alias") is not None or w.args.get("spec") is not None:
            raise _refuse(
                f"{_sql(w)}: a named window and a frame are not read in Snowflake SQL yet",
                "write the PARTITION BY and ORDER BY in the OVER (…)",
                "WINDOW",
            )
        if w.args.get("order") is None:
            raise _refuse(
                f"{_sql(w)} has no ORDER BY, which Snowflake rejects",
                "add one to the OVER (…)",
                "WINDOW",
            )
    for select in tree.find_all(sge.Select):
        qualify = select.args.get("qualify")
        if qualify is not None and not any(
            _own(select, part, sge.Window) for part in (qualify, *select.expressions)
        ):
            raise _refuse(
                "QUALIFY in a query without a window function, which Snowflake rejects",
                "write HAVING or WHERE",
                "QUALIFY",
            )
    return tree


#: Marks the parentheses around a window's sort key, which `_paren` checks the type of.
_WINDOW_KEY = "snowflake_window_key"


def _mark_window_keys(tree: Any) -> Any:
    """Put each partition key and sort key of a window in marked parentheses: the shared
    lift doesn't ask for their types, so `_paren` does."""

    def marked(key: Any, kind: str) -> Any:
        paren = sge.Paren(this=key.copy())
        paren.meta[_WINDOW_KEY] = kind
        return paren

    for w in tree.find_all(sge.Window):
        w.set("partition_by", [marked(k, "partitioned") for k in w.args.get("partition_by") or []])
        for key in w.args["order"].expressions:
            key.set("this", marked(key.this, "ordered"))
    return tree


def _compare_cases(tree: Any) -> Any:
    """Read `CASE x WHEN v THEN …` as `CASE WHEN x = v THEN …`, so that `x` and `v` are
    compared as `=` compares them (`_compared`)."""
    for case in reversed(list(tree.find_all(sge.Case))):  # an operand's own CASE first
        if (operand := case.this) is None:
            continue
        for when in case.args["ifs"]:
            sides = [sge.Paren(this=e.copy()) for e in (operand, when.this)]
            when.set("this", sge.EQ(this=sides[0], expression=sides[1]))
        case.set("this", None)
    return tree


def _not_in(tree: Any) -> Any:
    """Read `x <> ALL (SELECT …)`, as SQLGlot's Snowflake dialect parses `x NOT IN
    (SELECT …)`, as `NOT x IN (SELECT …)`."""
    for node in list(tree.find_all(sge.NEQ)):
        if isinstance(node.expression, sge.All):
            query = node.expression.this
            query = query if isinstance(query, sge.Subquery) else sge.Subquery(this=query)
            node.replace(sge.Not(this=sge.In(this=node.this, query=query)))
    return tree


def _check_text(tree: Any) -> Any:
    """Refuse what SQLGlot's tree reads otherwise than Snowflake, or what is not read yet:
    a chain of comparisons, `IS` of anything but NULL, `* ILIKE`, `UNION … BY NAME`,
    `FOR UPDATE`, `COUNT` of several arguments, and a set operation or a join kind
    Snowflake doesn't have."""
    for star in tree.find_all(sge.Star):
        if star.args.get("ilike"):
            raise _refuse("* ILIKE is not read in Snowflake SQL yet", "name the columns", "*")
    for select in tree.find_all(sge.Select):
        if select.args.get("locks"):
            raise _refuse("FOR UPDATE is not read in Snowflake SQL", "leave it out", "FOR UPDATE")
    for count in tree.find_all(sge.Count):
        if count.expressions:
            raise _refuse(
                f"{_sql(count)} of several arguments is not read in Snowflake SQL yet",
                "write COUNT(IFF(a IS NOT NULL AND b IS NOT NULL, 1, NULL))",
                "COUNT",
            )
    for node in tree.find_all(*_EQUALITY):
        if isinstance(node.expression, _ORDER):
            raise _refuse(
                f"{_sql(node)} chains = or <> with an order comparison",
                "put the comparison you mean first in parentheses",
                "COMPARISON",
            )
    for node in tree.find_all(sge.Is):
        if not isinstance(node.expression, sge.Null):
            raise _refuse(
                f"{_sql(node)} is not read in Snowflake SQL yet",
                "write COALESCE(x, FALSE), or COALESCE(NOT x, FALSE)",
                "IS",
            )
    for node in tree.find_all(sge.SetOperation):
        if node.args.get("by_name"):
            raise _refuse(
                "a set operation BY NAME is not read in Snowflake SQL yet",
                "write the columns of both sides in one order",
                "SET OPERATION",
            )
        if isinstance(node, sge.Except | sge.Intersect) and node.args.get("distinct") is False:
            name = "EXCEPT ALL" if isinstance(node, sge.Except) else "INTERSECT ALL"
            raise _refuse(
                f"Snowflake has no {name}", f"write {name.removesuffix(' ALL')}", "SET OPERATION"
            )
    for join in tree.find_all(sge.Join):
        method, kind = (join.method or "").upper(), (join.kind or "").upper()
        if method not in ("", "NATURAL") or kind not in ("", "INNER", "OUTER", "CROSS"):
            raise _refuse(
                f"{_sql(join)} is not read in Snowflake SQL yet",
                "write an inner, left, right, full or cross join",
                "JOIN",
            )
    return tree


#: Tokens that end an operand: a `+` after any other is a unary plus.
_OPERAND_ENDS = frozenset(
    {"NUMBER", "STRING", "VAR", "IDENTIFIER", "R_PAREN", "R_BRACKET", "NULL", "TRUE", "FALSE"}
    | {"END"}
)


def _check_tokens(query: str, tokens: Sequence[Any]) -> None:
    """Refuse a unary `+`, which SQLGlot drops, a number with an exponent, and a string
    with a backslash, whose escapes are not read yet."""
    prev = None
    for t in tokens:
        kind = t.token_type.name
        if kind == "PLUS" and (prev is None or prev.token_type.name not in _OPERAND_ENDS):
            raise _refuse(
                "a unary + is not read in Snowflake SQL", "write the value without it", "unary +"
            )
        if kind == "NUMBER" and "e" in t.text.lower():
            raise _refuse(
                f"the number {t.text} is not read in Snowflake SQL yet",
                "write it without an exponent",
                "LITERAL",
            )
        if kind == "STRING" and "\\" in query[t.start : t.end + 1]:
            raise _refuse(
                "a string with a backslash is not read in Snowflake SQL yet",
                "write the character itself",
                "LITERAL",
            )
        prev = t


# -- columns of a type the lift doesn't read ------------------------------------

#: The columns of a source the lift doesn't read, by name in upper case: the table, the
#: column and its type.
Unread = Mapping[str, tuple[str, str, Any]]


def _readable(t: Any) -> bool:
    """Whether the lift reads a column of type `t`. One listed as a NUMBER alone may have
    any scale."""
    return _plain(t) and not (t.is_decimal() and t.precision is None)


def _refuse_column(table: str, column: str, t: Any, why: str = "") -> SqlUnsupported:
    if t.is_decimal():
        return _refuse(
            f"the column {column} of {table} is listed as a NUMBER without its precision and "
            f"scale, and NUMBER alone may have any{why}",
            "write the type in full, in a dbt project's YAML for example as "
            "`data_type: number(12,2)`",
            "NUMBER",
        )
    kind = (
        ""
        if t.is_unknown()
        else " (semi-structured)"
        if t.is_nested() or t.is_json()
        else f" ({t})"
    )
    return _refuse(
        f"the column {column} of {table} has a type{kind} that is not read in Snowflake SQL "
        f"yet{why}",
        "name the other columns in place of *" if why else "leave the column out",
        "COLUMN",
    )


class _Unread:
    """Which columns the lift doesn't read a query uses. The others leave the schemas
    before the lift, so what would notice that is refused here: a use by name, a `*` in
    the result, in DISTINCT, in a set operation or by position, and a natural join."""

    def __init__(self, tree: Any, unread: Mapping[str, Unread]) -> None:
        self.tree, self.unread = tree, unread
        self.seen: dict[int, Unread] = {}

    def table(self, node: Any) -> Unread:
        """Those of the table `node` names."""
        out: dict[str, tuple[str, str, Any]] = {}
        for table, columns in self.unread.items():
            if _reads(node, table):
                out |= columns
        return out

    def source(self, node: Any) -> Unread:
        """Those of a source of a FROM or a JOIN."""
        found: Unread = {}
        if isinstance(node, sge.Subquery):
            found = self.output(node.this)
        elif isinstance(node, sge.Table) and isinstance(node.this, sge.Identifier):
            cte = None if node.args.get("db") else _with_around(node, _name(node.this))
            found = self.table(node) if cte is None else self.output(cte.this)
            if cte is not None and cte.alias_column_names:
                self.none(found, "; WITH names the columns by their positions")
        if node.alias_column_names:
            self.none(found, "; the alias names the columns by their positions")
        return found

    def sources(self, select: Any) -> dict[str, Unread]:
        """Those of each source of `select`, by the source's name."""
        from_ = select.args.get("from_")
        nodes = [from_.this] if from_ is not None else []
        nodes += [j.this for j in select.args.get("joins") or ()]
        out: dict[str, Unread] = {}
        for i, node in enumerate(nodes):
            alias = node.args.get("alias")
            named = alias.this if alias is not None else node.this
            name = _name(named) if isinstance(named, sge.Identifier) else f"{i}"
            out[name] = {**out.get(name, {}), **self.source(node)}
        return out

    def output(self, query: Any) -> Unread:
        """Those a `*` brings to the output of `query`."""
        while isinstance(query, sge.Subquery):
            query = query.this
        if id(query) in self.seen:
            return self.seen[id(query)]
        self.seen[id(query)] = {}  # a query that reads itself is refused elsewhere
        out: dict[str, tuple[str, str, Any]] = {}
        if isinstance(query, sge.SetOperation):
            out = {**self.output(query.this), **self.output(query.expression)}
        elif isinstance(query, sge.Select):
            sources = self.sources(query)
            for e in query.expressions:
                star = e.this if isinstance(e, sge.Column) else e
                if not isinstance(star, sge.Star):
                    continue
                of = [_name(e.args["table"])] if e.args.get("table") else list(sources)
                gone = {_name(getattr(c, "this", c)) for c in star.args.get("except_") or ()}
                for name in of:
                    out |= {c: v for c, v in sources.get(name, {}).items() if c not in gone}
        self.seen[id(query)] = out
        return out

    def none(self, unread: Unread, why: str) -> None:
        for table, column, t in unread.values():
            raise _refuse_column(table, column, t, why)

    def check(self) -> None:
        self.none(self.output(self.tree), "; * brings it into the result")
        for node in self.tree.find_all(sge.SetOperation):
            self.none(self.output(node), "; * brings it into a set operation")
        for node in self.tree.find_all(sge.In):
            if (query := node.args.get("query")) is not None:
                self.none(self.output(query), "; * brings it into IN")
        for node in self.tree.find_all(sge.Subquery):
            if not isinstance(node.parent, sge.From | sge.Join | sge.Exists | sge.SetOperation):
                self.none(self.output(node), "; * brings it into a value")
        for select in self.tree.find_all(sge.Select):
            self.select(select)
        for column in self.tree.find_all(sge.Column):
            self.column(column)

    def select(self, select: Any) -> None:
        sources = self.sources(select)
        every = {c: v for unread in sources.values() for c, v in unread.items()}
        if not every:
            return
        brought = self.output(select)
        if select.args.get("distinct"):
            self.none(brought, "; * brings it into DISTINCT")
        group, order = select.args.get("group"), select.args.get("order")
        keys = [*(group.expressions if group else ()), *(o.this for o in order or ())]
        if (group and group.args.get("all")) or any(
            isinstance(k, sge.Literal) or _name(k.alias_or_name) == "ALL" for k in keys
        ):
            self.none(brought, "; * brings it before a column named by its position")
        for star in _own(select, select, sge.Star):
            top = star.parent if isinstance(star.parent, sge.Column) else star
            if top.parent is not select and not (top is star and isinstance(top.parent, sge.Count)):
                self.none(every, "; * reads it")
        for join in select.args.get("joins") or ():
            if (join.method or "").upper() == "NATURAL":
                self.none(every, "; a natural join may compare it")
            for i in join.args.get("using") or ():
                if (found := every.get(_name(getattr(i, "this", i)))) is not None:
                    raise _refuse_column(*found)

    def column(self, column: Any) -> None:
        """Refuse a column the lift doesn't read, by the source it may be of."""
        select = column.find_ancestor(sge.Select)
        if select is None or isinstance(column.this, sge.Star):
            return
        if column.find_ancestor(sge.Star, sge.Select) is not select:  # `* EXCLUDE (c)`
            return
        table = column.args.get("table")
        for query in (select, *_around(select)):
            sources = self.sources(query)
            if table is not None:
                if _name(table) not in sources:
                    continue
                sources = {"": sources[_name(table)]}
            for unread in sources.values():
                if (found := unread.get(_name(column.this))) is not None:
                    raise _refuse_column(*found)
            if table is not None:
                return


def _leave_out(tree: Any, unread: Mapping[str, Unread]) -> Any:
    """Take the columns that left the schemas (`_drop_unread`) out of each `* EXCLUDE`,
    unless another source of the query has one of the name."""
    uses = _Unread(tree, unread)
    for star in list(tree.find_all(sge.Star)):
        select = star.find_ancestor(sge.Select)
        if select is None or not star.args.get("except_"):
            continue
        gone = {c for columns in uses.sources(select).values() for c in columns}
        gone -= _inputs(select) or set()
        kept = [c for c in star.args["except_"] if _name(getattr(c, "this", c)) not in gone]
        star.set("except_", kept or None)
    return tree


def _drop_unread(
    query: str, schemas: Mapping[str, Any]
) -> tuple[Mapping[str, Any], Mapping[str, Unread]]:
    """`schemas` without the columns the lift doesn't read, once `query` uses none, and
    those columns."""
    unread: dict[str, Unread] = {}
    kept: dict[str, Any] = {}
    for table, schema in schemas.items():
        gone = {c.upper(): (table, c, t) for c, t in schema.items() if not _readable(t)}
        left = {c: t for c, t in schema.items() if _readable(t)}
        twice = gone.keys() & {c.upper() for c in left} or len(gone) + len(left) < len(schema)
        kept[table] = schema if twice else ibis.schema(left)  # `_check_case` refuses it
        if gone:
            unread[table] = gone
    if not unread:
        return schemas, {}
    try:
        tree = sqlglot.parse_one(query, read="snowflake")
    except sqlglot.errors.SqlglotError:
        return kept, {}  # the lift says why it can't be read
    uses = _Unread(tree, unread)
    for node in tree.find_all(sge.Table):
        if isinstance(node.this, sge.Identifier) and not all(
            len(kept[t]) for t, *_ in uses.table(node).values()
        ):
            uses.none(uses.source(node), "; the table has no column that is")
    uses.check()
    return {table: schema for table, schema in kept.items() if len(schema)}, unread


# -- types --------------------------------------------------------------------


def _number(t: Any) -> bool:
    return t.is_decimal() or t.is_integer()


def _digits(t: Any) -> tuple[int, int]:
    """`(precision, scale)` of a number; an integer type at the digits it can hold."""
    return (t.precision, t.scale) if t.is_decimal() else (19 if t.nbytes == 8 else 10, 0)


def _compares(types: Sequence[Any]) -> bool:
    """Whether Snowflake compares numbers of `types` by their value: brought to the most
    integer digits and the largest scale, they fit 38 digits. Past that a value may
    raise in place of being compared."""
    ds = [_digits(t) for t in types]
    return max(p - s for p, s in ds) + max(s for _, s in ds) <= MAX_DIGITS


def _plain(t: Any) -> bool:
    """The types the lift reads: numbers, doubles, text, booleans, dates and timestamps
    without a zone."""
    if t.is_timestamp():
        return t.timezone is None
    return (
        _number(t)
        or t.is_float64()
        or t.is_string()
        or t.is_boolean()
        or t.is_date()
        or t.is_null()
    )


def values(construct: str, operands: Sequence[Any], result: Any) -> bool:
    """The signatures the lift reads Snowflake's SQL at. `CAST` has its own
    (`_cast_reads`), `SUM` is read of whole numbers, and numbers are compared where
    their common type holds both (`_compares`)."""
    if not all(map(_plain, [*operands, result])):
        return False
    construct = construct.removesuffix(OVER)
    known = [t for t in operands if not t.is_null()]
    if construct == "Cast":
        return all(_cast_reads(t, result) for t in known)
    if construct == "Sum":
        return all(_number(t) and _digits(t)[1] == 0 for t in operands)
    if construct == "Neg":
        return all(map(_number, known))
    if construct == "DPipe":
        return all(t.is_string() for t in known)
    if construct in _COMPARED and known and all(map(_number, known)):
        return _compares(known)
    return True


def _cast_reads(source: Any, target: Any) -> bool:
    """The casts the lift reads: between numbers, rounding half away from zero
    and raising where the value doesn't fit; a number or a boolean to text; between
    dates and timestamps; and to the type a value has. A text to a date is a constant
    `_cast` checked."""
    if _number(target):
        return _number(source)
    if target.is_string():
        return source.is_string() or source.is_boolean() or _number(source)
    if target.is_date():
        return source.is_date() or source.is_timestamp() or source.is_string()
    if target.is_timestamp():
        return source.is_date() or source.is_timestamp()
    return (target.is_boolean() and source.is_boolean()) or (
        target.is_float64() and source.is_float64()
    )


def coerces(source: Any, target: Any) -> bool:
    """The conversions Snowflake makes where the text says none: a number to one with at
    least its scale, raising where the 38 digits don't hold it, and a date to its
    midnight."""
    if source.is_integer() and target.is_integer():
        return target.nbytes >= source.nbytes
    if _number(source) and target.is_decimal():
        return target.scale >= _digits(source)[1]
    return source.is_date() and target.is_timestamp() and target.timezone is None


def orders(t: Any) -> bool:
    """The types whose order the lift reads, for `MIN`, `MAX` and sort keys: numbers, dates
    and timestamps without a zone. Text and booleans are not read yet, and doubles
    neither: Snowflake sorts -0.0 before 0.0, which the reference ties."""
    return _number(t) or t.is_date() or (t.is_timestamp() and t.timezone is None)


def _decimal_measure(name: str, d: tuple[int, int]) -> tuple[int, int]:
    """The type of `SUM` of a `NUMBER(p, s)`: twelve more digits."""
    return min(d[0] + 12, MAX_DIGITS), d[1]


def _partial_sums(name: str, t: Any) -> tuple[Any, str] | None:
    """Past 19 digits a sum of fewer than 2^63 rows can leave Snowflake's 128 bits on the
    way, in an order of the rows Snowflake chooses, and raise. The plan asks more: that
    no partial sum passes 38 digits."""
    if name == "sum" and t.is_decimal() and t.precision > 19:
        return dt.Decimal(MAX_DIGITS, t.scale, nullable=True), "sf-ev-043"
    return None


# -- translations -------------------------------------------------------------

_DATE = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])")


def _check_date_text(node: Any, es: Sequence[E]) -> None:
    """Refuse a text beside a date other than `YYYY-MM-DD`, which Snowflake reads in many
    formats, and one beside a timestamp."""
    texts = [e for e in es if e.type.is_string()]
    if not texts or not any(e.type.is_date() or e.type.is_timestamp() for e in es):
        return
    if any(e.type.is_timestamp() for e in es):
        raise _refuse(
            f"{_sql(node)} compares a timestamp with a text, which is not read in Snowflake "
            "SQL yet",
            "cast the timestamp to DATE and write the text as YYYY-MM-DD",
            "TIMESTAMP",
        )
    for e in texts:
        if not (e.constant and (e.value is None or _DATE.fullmatch(e.value))):
            raise _refuse(
                f"{_sql(node)} reads a text as a date, which Snowflake does in many formats",
                "write the date as 'YYYY-MM-DD'",
                "DATE",
            )


def _constant(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """A number, or minus one, as Snowflake types it: with the digits after the point up to
    the last that isn't zero, so `1.50` has one and `0.0` none."""
    negative = isinstance(node, sge.Neg)
    text = (node.this if negative else node).this
    whole, point, rest = text.partition(".")
    whole, rest = whole.lstrip("0") or "0", rest.rstrip("0")
    digits = len(whole + rest)
    if digits > MAX_DIGITS:
        raise _refuse(
            f"the number {text} has more than {MAX_DIGITS} digits",
            "write it with fewer digits",
            "LITERAL",
        )
    if not point and len(whole) < 19:  # it fits 64 bits
        return SHARED[type(node)](lf, node, sub, scope)
    v = Decimal(f"{'-' if negative else ''}{whole}.{rest}")
    t = dt.Decimal(digits, len(rest), nullable=True)
    return E(literal(v, t), t, v)


def _literal(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    rule = SHARED[sge.Literal] if node.is_string else _constant
    return rule(lf, node, sub, scope)


def _neg(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    number = isinstance(node.this, sge.Literal) and not node.this.is_string
    return (_constant if number else SHARED[sge.Neg])(lf, node, sub, scope)


def _paren(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """`(x)`, and a window's key (`_mark_window_keys`): a sort key of a type `orders` has,
    and a partition key that is no double, as -0.0 and 0.0 may be two partitions."""
    e = sub(node.this)
    key = node.meta.get(_WINDOW_KEY)
    if key == "partitioned" and e.type.is_floating():
        raise _refuse(
            f"a window partitioned by {_sql(node.this)} has a double as its key, which is not "
            "read in Snowflake SQL yet",
            "partition by a number, a date or a text",
            "WINDOW",
        )
    if key == "ordered" and not (e.type.is_null() or orders(e.type)):
        raise _refuse(
            f"a window ordered by {_sql(node.this)} orders {e.type} values, which is not read "
            "in Snowflake SQL yet",
            "order by a number, a date or a timestamp",
            "WINDOW",
        )
    return e


def _coalesce(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """`COALESCE` whose later arguments fit the result's type: Snowflake converts them
    also where an earlier one has a value, and raises on a number that doesn't fit."""
    sub = read_once(sub)
    out = SHARED[sge.Coalesce](lf, node, sub, scope)
    if not out.type.is_decimal():
        return out
    room = out.type.precision - out.type.scale
    for arg in node.expressions:
        t = sub(arg).type
        if _number(t) and _digits(t)[0] - _digits(t)[1] > room:
            raise _refuse(
                f"{_sql(node)}: Snowflake converts {_sql(arg)}, a {t}, to {out.type} also where "
                "an earlier argument has a value, and raises on a number that doesn't fit there",
                "cast it to fewer digits, such as NUMBER(18, 0)",
                "COALESCE",
            )
    return out


def _check_numbers(node: Any, types: Sequence[Any]) -> None:
    """Refuse a comparison of numbers whose common type may not hold them (`_compares`)."""
    numbers = [t for t in types if not t.is_null()]
    if numbers and all(map(_number, numbers)) and not _compares(numbers):
        raise _refuse(
            f"{_sql(node)} compares {' and '.join(dict.fromkeys(map(str, numbers)))}: "
            f"Snowflake brings both to {MAX_DIGITS} digits, and raises on a number that "
            "doesn't fit there",
            "cast the one with more integer digits to fewer, such as NUMBER(18, 0)",
            "COMPARISON",
        )


def _in_query(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """`x IN (SELECT y …)`, as the shared rule reads it, once `x` and `y` are checked as
    `x = y` is. The shared rule doesn't give the type of `y`."""
    needle = sub(node.this)
    rel, cols = lf.nested(node.args["query"], scope)
    if len(cols) != 1:
        raise _refuse("an IN subquery must return one column", "select one column", "IN")
    t = cols[0].type.copy(nullable=True)
    _check_numbers(node, [needle.type, t])
    if not needle.type.is_null() and lf.common([needle, E({}, t)], "IN") != t:
        raise _refuse(
            f"{_sql(node)}: IN of a {needle.type} in a subquery of {t} is not read in Snowflake "
            "SQL yet",
            "cast the subquery's column to the type of the value",
            "IN",
        )
    found = {"inPredicate": {"needles": [lf.to(needle, t).json], "haystack": rel}}
    return E({"subquery": found}, dt.boolean)


def _compared(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """A comparison, `IN` or `BETWEEN`, once a text beside a date is checked."""
    if isinstance(node, sge.In) and node.args.get("query"):
        return _in_query(lf, node, sub, scope)
    sub = read_once(sub)
    parts = [node.this]
    if isinstance(node, sge.In):
        parts += node.expressions
    elif isinstance(node, sge.Between):
        parts += [node.args["low"], node.args["high"]]
    else:
        parts.append(node.expression)
    saved, lf.shared = lf.shared, None  # as the shared rule reads an upper bound
    try:
        es = [sub(p) for p in parts]
    finally:
        lf.shared = saved
    _check_date_text(node, es)
    _check_numbers(node, [e.type for e in es])
    # `orders` leaves doubles out for the sorts; a comparison of two is the reference's.
    # Only this node reads the wider one: its operands are lifted above.
    surface = lf.surface
    lf.surface = dataclasses.replace(surface, orders=lambda t: orders(t) or t.is_float64())
    try:
        return SHARED[type(node)](lf, node, sub, scope)
    finally:
        lf.surface = surface


def _cast(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """`CAST(x AS T)` and `x::T`. A cast to text of a stated length raises on a longer
    one, which the plan's type doesn't say: refused. A cast to a timestamp keeps every
    digit of the value, so it is the value itself, a date's its midnight."""
    sub = read_once(sub)
    a = sub(node.this)
    target = node.to
    if target.is_type(*sge.DataType.TEXT_TYPES) and not _is_text(target):
        raise _refuse(
            f"{_sql(node)}: a text longer than the type raises in Snowflake, which is not read yet",
            "cast to VARCHAR without a length",
            "CAST",
        )
    if target.is_type("timestampltz", "timestamptz"):
        raise _refuse(
            f"{_sql(node)}: a timestamp with a time zone is not read in Snowflake SQL yet",
            "cast to TIMESTAMP_NTZ",
            "CAST",
        )
    if a.type.is_string() and target.is_type("date"):
        _check_date_text(node, [a, dataclasses.replace(a, type=dt.date)])
    if target.is_type("timestamp", "timestampntz"):
        wanted = int(target.expressions[0].name) if target.expressions else 9
        if a.type.is_date():
            return lf.to(a, dt.Timestamp(scale=6, nullable=True), written=True)
        had = a.type.scale if a.type.is_timestamp() and a.type.scale is not None else 9
        if a.type.is_timestamp() and a.type.timezone is None and had <= wanted:
            return a
        raise _refuse(
            f"{_sql(node)} of a {a.type} is not read in Snowflake SQL yet",
            "read the column as a TIMESTAMP_NTZ, or cast it in Ibis",
            "CAST",
        )
    return SHARED[sge.Cast](lf, node, sub, scope)


TRANSLATIONS: Mapping[type, Any] = {
    sge.Cast: _cast,
    sge.Coalesce: _coalesce,
    sge.Literal: _literal,
    sge.Neg: _neg,
    sge.Paren: _paren,
    **dict.fromkeys((*_EQUALITY, *_ORDER, sge.In, sge.Between), _compared),
}


@functools.cache
def snowflake_sql() -> Surface:
    """Snowflake's SQL as the lift reads it. Its own semantics is the portable
    semantics: no construct of `RULES` reads an option the two differ on."""
    return Surface(
        "snowflake",
        "Snowflake",
        Profile("snowflake"),
        null_ordering="nulls_are_large",
        types=SnowflakeType,
        catalog="DB",
        db="PUBLIC",
        rules=RULES,
        syntax=SYNTAX,
        values=values,
        coerces=coerces,
        orders=orders,
        loose=LOOSE,
        decimal_measure=_decimal_measure,
        partial_sums=_partial_sums,
        translations=TRANSLATIONS,
        issue=ISSUE,
        checks=(_check_tokens,),
        rewrites=(
            _check_case,
            _check_ctes,
            _bind_aliases,
            _check_coalesce,
            _check_windows,
            _check_text,
            _not_in,
            _mark_window_keys,
            _compare_cases,
        ),
    )


def _renamed(plan: Any, names: Mapping[str, str]) -> Any:
    """`plan` with each table it reads under the name `names` gives it."""
    if isinstance(plan, list):
        return [_renamed(v, names) for v in plan]
    if not isinstance(plan, dict):
        return plan
    out = {k: _renamed(v, names) for k, v in plan.items()}
    if (table := out.get("namedTable")) is not None:
        out["namedTable"] = {**table, "names": [names.get(n, n) for n in table["names"]]}
    return out


def lift_snowflake(query: str, schemas: Mapping[str, Any], semantics: str = "snowflake") -> Lifted:
    """Snowflake's SQL `query` lifted to a plan over the Ibis schemas `schemas` (by table
    name), under the profile `semantics` names (`"snowflake"` or `"portable"`)."""
    # The shared lift quotes the name of a table it resolves, which Snowflake's dialect
    # then takes by its case: the lift gets the names in upper case, and the plan the
    # caller's.
    names: dict[str, str] = {}
    for name in schemas:
        if (other := names.setdefault(name.upper(), name)) != name:
            raise _refuse(
                f"the tables {other} and {name} differ only in case", "rename one of them", "FROM"
            )
    upper = {folded: schemas[name] for folded, name in names.items()}
    read, unread = _drop_unread(query, upper)
    surface = snowflake_sql()
    if unread:
        first = functools.partial(_leave_out, unread=unread)
        surface = dataclasses.replace(surface, rewrites=(first, *surface.rewrites))
    lifted = lift(query, read, semantics, surface=surface)
    return dataclasses.replace(lifted, plan=_renamed(lifted.plan, names))
