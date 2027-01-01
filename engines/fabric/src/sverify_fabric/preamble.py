"""The `IF object_id(…) IS NOT NULL` preamble, read as its `SET` (ruling 396,
#3016 slice 2b).

A Warehouse item that loads incrementally opens with its target's high-water
mark:

    declare @held int = -1;
    if object_id(N'[S].[T]') is not null
    begin
        set @held = (select coalesce(max([Epoch]), -1) from [S].[T]);
    end;
    select … from [Core].[Source] as p where p.[Epoch] > @held;

Where `T` is absent the block is skipped and `@held` keeps its declared value;
where `T` is empty the `SET` gives the same value (G2). So the block reads as
its `SET` over `T`'s catalog relation, and a verdict covers both: no
assumption about whether `T` exists. Each read of `@held` becomes the `SET`'s
subquery, a scalar subquery of one row (G3).
Any other shape is refused (G1), as is a `SET` whose value at an empty `T`
differs from the declared one (G2) and a `T` the catalog lacks (G4).
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Mapping
from typing import Any

import sqlglot
import sqlglot.expressions as sge
from sqlglot.tokens import TokenType

from sverify.sql_lift import SqlUnsupported

#: The issue every refusal names.
ISSUE = 3016

#: The integer types a variable may be declared with, by width.
_WIDTHS = {sge.DataType.Type.INT: 32, sge.DataType.Type.BIGINT: 64}
#: The T-SQL names of the integer widths.
_INTS = {0: "NULL", 8: "tinyint", 16: "smallint", 32: "int", 64: "bigint"}


def _refused(text: str, hint: str | None = None) -> SqlUnsupported:
    return SqlUnsupported(text, hint=hint, issue=ISSUE, construct="IF OBJECT_ID")


#: One run of whitespace, one line comment or one block comment. The loop in
#: `_opening` skips them one at a time, so no match backtracks into another.
_GAP = re.compile(r"\s+|--[^\n]*|/\*.*?\*/", re.S)
_WORD = re.compile(r"\w+")


def _opening(query: str) -> str | None:
    """`query`'s first word, past whitespace and comments, in linear time."""
    at = 0
    while (gap := _GAP.match(query, at)) is not None:
        at = gap.end()
    word = _WORD.match(query, at)
    return None if word is None else word[0]


def script(query: str) -> list[Any] | None:
    """`query`'s statements when it opens with `DECLARE` or `IF`, the start of
    a preamble, else None: a query that opens otherwise goes to the lift
    unparsed here."""
    opening = _opening(query)
    if opening is None or opening.lower() not in ("declare", "if"):
        return None
    # Pipe syntax, and two strings side by side: SQLGlot's tree no longer shows them, and the
    # lift refuses them as written (SG-19, SG-22).
    tsql = sqlglot.Dialect.get_or_raise("tsql")
    tokens = tsql.tokenize(query)
    kinds = [t.token_type for t in tokens]
    if TokenType.PIPE_GT in kinds or (TokenType.STRING,) * 2 in itertools.pairwise(kinds):
        return None
    return [s for s in tsql.parser().parse(tokens, query) if s is not None]


def _name(table: sge.Table) -> str:
    return f"{table.db}.{table.name}" if table.db else table.name


def _int(node: sge.Expression) -> int | None:
    """The integer literal `node` is, past a sign and parentheses."""
    sign = 1
    while isinstance(node, sge.Paren | sge.Neg):
        if isinstance(node, sge.Neg):
            sign = -sign
        node = node.this
    if isinstance(node, sge.Literal) and node.is_int:
        return sign * int(node.this)
    return None


def _fits(n: int, width: int) -> bool:
    return -(2 ** (width - 1)) <= n < 2 ** (width - 1)


#: A value at an empty `T`: an integer, or None for NULL.
Value = int | None


def _at_empty(node: sge.Expression, t: str) -> Value:
    """`node`'s value over an empty `T` (G2): a literal is itself, `MAX` and
    `MIN` of no rows are NULL, `COALESCE` is its first non-NULL argument. Any
    other form is refused, naming it."""
    while isinstance(node, sge.Paren):
        node = node.this
    if (n := _int(node)) is not None:
        return n
    if isinstance(node, sge.Null):
        return None
    if isinstance(node, sge.Max | sge.Min) and isinstance(node.this, sge.Column):
        return None
    if isinstance(node, sge.Coalesce) and not (node.args.get("is_null") or node.args.get("is_nvl")):
        for arg in [node.this, *node.expressions]:
            if (v := _at_empty(arg, t)) is not None:
                return v
        return None
    raise _refused(
        f"{node.sql('tsql')} in the SET over {t} is not read: the lift decides its "
        "value at an empty table only for a literal, MAX, MIN and COALESCE (ruling 396 G2)"
    )


def _type_of(node: sge.Expression, schema: Any, t: str) -> int:
    """The integer width of `node`, a G2 form over `schema`: an integer
    literal is an `int`, `MAX` and `MIN` keep their column's type, `COALESCE`
    takes its widest argument's."""
    while isinstance(node, sge.Paren):
        node = node.this
    if _int(node) is not None:
        # A literal past int is a decimal in T-SQL, which the lift refuses.
        return 32
    if isinstance(node, sge.Null):
        return 0
    if isinstance(node, sge.Max | sge.Min):
        if node.this.name not in schema:
            raise _refused(f"{node.this.sql('tsql')} is not a column of {t}, which the SET reads")
        column = schema[node.this.name]
        if not column.is_integer():
            raise _refused(f"{node.sql('tsql')} is not an integer: the SET reads integers")
        return column.nbytes * 8
    return max(_type_of(a, schema, t) for a in [node.this, *node.expressions])


def _shape(statements: list[Any]) -> tuple[Any, Any, Any]:
    """The script's `DECLARE`, `IF` and `SELECT` (G1). SQLGlot puts the
    statements after the block's `END` into the block, after an
    `EndStatement`: they are split back out here."""
    rest: list[Any] = []
    block: list[Any] = []
    if len(statements) >= 2 and isinstance(statements[1], sge.IfBlock):
        true = statements[1].args.get("true")
        items = list(true.expressions) if isinstance(true, sge.Block) else []
        ends = [i for i, s in enumerate(items) if isinstance(s, sge.EndStatement)]
        if ends:
            block, rest = items[: ends[0]], items[ends[0] + 1 :]
        rest += statements[2:]
    shaped = (
        len(statements) >= 2
        and isinstance(statements[0], sge.Declare)
        and isinstance(statements[1], sge.IfBlock)
        and not statements[1].args.get("false")
        and len(block) == 1
        and isinstance(block[0], sge.Set)
        and len(rest) == 1
        and isinstance(rest[0], sge.Select)
    )
    if not shaped:
        raise _refused(
            "a script is read only as DECLARE @v, then IF object_id(N'<schema>.<table>') "
            "IS NOT NULL BEGIN SET @v = (<subquery>) END, then one SELECT (ruling 396 G1)",
            hint="write the item as one SELECT",
        )
    return statements[0], statements[1], rest[0]


def read(statements: list[Any], schemas: Mapping[str, Any]) -> str:
    """`statements`, a preamble and a `SELECT` (from `script`), as one
    `SELECT` whose reference value is the script's (ruling 396).

    Raises:
        SqlUnsupported: The script is not of G1's shape, fails G2's check, or
            names a target the catalog lacks (G4).
    """
    declare, guard, select = _shape(statements)

    # DECLARE @v int|bigint [= integer literal]: one variable.
    items = declare.expressions
    item = items[0] if len(items) == 1 else None
    var = item.this[0] if item is not None and len(item.this) == 1 else None
    kind: Any = item.args.get("kind") if item is not None else None
    width = _WIDTHS.get(kind.this) if isinstance(kind, sge.DataType) else None
    # SQLGlot gives `default=False` where the DECLARE has none.
    default = (item.args.get("default") or None) if item is not None else None
    before = _int(default) if default is not None else None
    if (
        not isinstance(var, sge.Parameter)
        or width is None
        or (default is not None and (before is None or not _fits(before, width)))
    ):
        raise _refused(
            f"{declare.sql('tsql')} is not read: the lift reads one int or bigint "
            "variable, declared with an integer literal or none (ruling 396 G1, V1)"
        )
    name = var.name

    # IF object_id(N'<schema>.<table>') IS NOT NULL
    cond = guard.this
    oid = cond.this.this if isinstance(cond, sge.Not) and isinstance(cond.this, sge.Is) else None
    if (
        not isinstance(oid, sge.ObjectId)
        or oid.args.get("expression") is not None
        or not isinstance(cond.this.expression, sge.Null)
    ):
        raise _refused(
            f"IF {cond.sql('tsql')} is not read: the lift reads IF object_id(N'<schema>.<table>') "
            "IS NOT NULL (ruling 396 G1)"
        )
    text = oid.this.this if isinstance(oid.this, sge.National | sge.Literal) else None
    target = sqlglot.exp.to_table(text, dialect="tsql") if isinstance(text, str) else None
    if target is None or not target.db or target.catalog:
        raise _refused(
            f"{oid.sql('tsql')} is not read: name the table by its schema and name (ruling 396 G1)"
        )
    t = _name(target)

    # SET @v = (SELECT <form> FROM T [WHERE …])
    set_items = guard.args["true"].expressions[0].expressions
    eq: Any = set_items[0].this if len(set_items) == 1 else None
    sub: Any = eq.expression if isinstance(eq, sge.EQ) else None
    inner: Any = sub.this if isinstance(sub, sge.Subquery) else None
    if not (
        isinstance(eq, sge.EQ)
        and isinstance(eq.this, sge.Parameter)
        and eq.this.name == name
        and isinstance(inner, sge.Select)
    ):
        raise _refused(
            f"the SET is not read: the lift reads SET @{name} = (<subquery>) (ruling 396 G1)"
        )
    source = inner.args.get("from_")
    tables = list(inner.find_all(sge.Table))
    if (
        source is None
        or len(tables) != 1
        or _name(tables[0]) != t
        or inner.args.get("joins")
        or len(inner.expressions) != 1
        or any(inner.args.get(k) for k in ("where", "group", "having", "limit", "top", "order"))
        or inner.find(sge.Parameter)
    ):
        raise _refused(
            f"{sub.sql('tsql')} is not read: the SET's subquery reads {t} alone, one value, "
            "with no WHERE, GROUP BY, TOP or variable (ruling 396 G1)"
        )
    # G4: T's schema types the subquery.
    schema = schemas.get(t)
    if schema is None:
        raise _refused(
            f"{t}, which the IF guards, is not in the catalog: its schema types the SET "
            "(ruling 396 G4)",
            hint=f"declare {t}'s schema beside the tables the SELECT reads",
        )
    form = inner.expressions[0]
    form = form.this if isinstance(form, sge.Alias) else form
    # A1a: one row, an aggregate: a MAX or MIN, and every column inside one.
    aggregated = all(c.find_ancestor(sge.Max, sge.Min) for c in form.find_all(sge.Column))
    if not form.find(sge.Max, sge.Min) or not aggregated:
        raise _refused(
            f"{form.sql('tsql')} is not read: the SET's value is an aggregate over {t}, "
            "with every column inside MAX or MIN, so it has one row (ruling 396 A1a)"
        )
    # G2: at an empty T, the SET leaves @v as the DECLARE set it.
    after = _at_empty(form, t)
    if after != before:
        shown = lambda v: "NULL" if v is None else str(v)  # noqa: E731
        raise _refused(
            f"@{name} is {shown(before)} where {t} is absent, and {shown(after)} where it "
            "is empty: the lift reads the IF as its SET only where the two agree "
            "(ruling 396 G2)",
            hint=f"declare @{name} with the value the SET gives over an empty {t}",
        )
    # A1c: the SET's conversion to @v's type must not raise, and a widening
    # would need a cast the lift doesn't read yet: the types must be equal.
    got = _type_of(form, schema, t)
    if got != width:
        raise _refused(
            f"{form.sql('tsql')} is {_INTS[got]}, and @{name} is {_INTS[width]}: the lift reads "
            "the SET only at the variable's own type (ruling 396 A1c)"
        )

    # G3: the SET's value where @v is read, as the scalar subquery it is. Its
    # forms (G2: literals, MAX and MIN of a column, COALESCE) over T alone
    # with no WHERE raise nowhere, so reading it per row gives the SET's value
    # and raises as the SET does: never.
    reads = [p for p in select.find_all(sge.Parameter) if p.name == name]
    if not reads or any(p.name != name for p in select.find_all(sge.Parameter)):
        raise _refused(
            f"the SELECT reads no @{name}, or another variable: the lift reads the "
            "preamble's variable only (ruling 396 G3)"
        )
    for p in reads:
        p.replace(sge.Subquery(this=inner.copy()))
    return select.sql("tsql")
