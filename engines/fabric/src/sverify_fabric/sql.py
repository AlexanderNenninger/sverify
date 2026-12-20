"""T-SQL as the Fabric Warehouse computes it, as sverify's lift reads it
(#3016, ruling F370): its `Surface`, its translations and the front end
`sverify_fabric.PLUGIN` registers. The lift itself is shared
(`sverify.sql_lift`).

The lift is a translation (D54): the plan's reference value is the value the
Warehouse computes, or the construct is refused, naming #3016. For each
construct in `RULES`, one of these holds, with the fact it names behind it:

* the portable semantics already agrees, and the lift reads the construct as it is:
  `AND`, `OR`, `NOT`, `IS NULL`, `WHERE` and integer comparisons
  (fabric-kleene), `int` and `bigint` `+`, `-`, `*` and negation
  (fabric-int-arith), `/` (fabric-int-divide), `[INNER] JOIN` and
  `LEFT [OUTER] JOIN` with an `ON` (fabric-joins), `MIN` and `MAX` of
  integers (fabric-min-max), `COALESCE` of integers (fabric-coalesce-type),
  scalar subqueries (fabric-scalar-subquery), a searched `CASE`, whose
  branch not taken is not evaluated, as in the portable profile's `ifThen`
  (fabric-case), a CTE that doesn't read itself (fabric-cte) and
  `UNION ALL` (fabric-union-all);
* a translation (`TRANSLATIONS`, `_searched`) writes the core expression a
  ruling or a fact sets: string `=` and `<>` as
  `rtrim(a, ' ') = rtrim(b, ' ')` (fabric-string-pad, F370 K1), `bit = 0`
  and `bit = 1` as a boolean (fabric-bit, B1 to B3), `%` with a raise at
  `MIN % -1` kept in the plan (fabric-int-modulus, F371 M1 and M2), and a
  simple `CASE x WHEN v` as the searched `CASE WHEN x = v` (fabric-case).

It reads under the portable semantics only (`semantics="portable"`): the Warehouse has
no Lean profile, so `semantics="fabric"` is refused (F370 C4). A string
comparison reads the collation `Latin1_General_100_BIN2_UTF8`
(fabric-collation-default), which `ASSUMES` names in every report; a
`COLLATE` clause is refused. An item may open with the incremental
`IF object_id(…)` preamble, which `preamble` reads as its `SET` (ruling 396).
"""

from __future__ import annotations

import functools
from collections.abc import Mapping, Sequence
from typing import Any

import ibis.backends.sql.dialects  # noqa: F401  (registers the `mssql` dialect MSSQLType reads)
import ibis.expr.datatypes as dt
import sqlglot.expressions as sge
from ibis.backends.sql.datatypes import MSSQLType

from sverify.sql_lift import (
    IS_PREDICATES,
    PORTABLE,
    E,
    Lifted,
    SqlUnsupported,
    Surface,
    fn,
    lift,
    literal,
    modulus,
    read_once,
    transform_up,
)
from sverify.sql_lift import (
    RULES as SHARED,
)
from sverify_fabric import preamble

#: The issue every refusal names.
ISSUE = 3016

#: The collation the reading assumes (fabric-collation-default), as reports
#: name it after the front end.
ASSUMES = "the Fabric Warehouse, collation Latin1_General_100_BIN2_UTF8"

#: The constructs the lift reads in T-SQL, by SQLGlot node class, each with
#: the Fabric fact (`engines/fabric/facts/`) that states what the Warehouse
#: computes for it. Each fact is confirmed on a Warehouse (F370 C3).
RULES: Mapping[str, str] = {
    # Conditions
    "Where": "fabric-kleene",
    "And": "fabric-kleene",
    "Or": "fabric-kleene",
    "Not": "fabric-kleene",
    "Is": "fabric-kleene",
    "Null": "fabric-kleene",
    "LT": "fabric-kleene",
    "LTE": "fabric-kleene",
    "GT": "fabric-kleene",
    "GTE": "fabric-kleene",
    # Translated: strings by their `rtrim` key (F370 K1), `bit` as a boolean
    # (fabric-bit), integers as they are (fabric-kleene)
    "EQ": "fabric-string-pad",
    "NEQ": "fabric-string-pad",
    # Integers
    "Literal": "fabric-int-arith",
    "Add": "fabric-int-arith",
    "Sub": "fabric-int-arith",
    "Mul": "fabric-int-arith",
    "Div": "fabric-int-divide",
    "Neg": "fabric-int-arith",
    "Mod": "fabric-int-modulus",
    # Relations and aggregates (slice 2a)
    "Join": "fabric-joins",
    "Max": "fabric-min-max",
    "Min": "fabric-min-max",
    "Coalesce": "fabric-coalesce-type",
    "Subquery": "fabric-scalar-subquery",
    # Slice 3b: CASE, CTEs and UNION ALL
    "Case": "fabric-case",
    "If": "fabric-case",
    "With": "fabric-cte",
    "CTE": "fabric-cte",
    "Union": "fabric-union-all",
    # The preamble, read as its SET (ruling 396, `preamble`)
    "IfBlock": "fabric-object-id-guard",
}

#: The node classes with no meaning of their own: names, aliases, the clauses
#: that hold the others, parentheses and `*`.
SYNTAX = frozenset(
    {"Select", "From", "Table", "TableAlias", "Alias", "Identifier", "Column", "Star", "Paren"}
)


def _refused(text: str, construct: str, hint: str | None = None) -> SqlUnsupported:
    return SqlUnsupported(text, hint=hint, issue=ISSUE, construct=construct)


def _bit_constant(node: sge.Expression) -> int | None:
    """The 0 or 1 an integer literal `node` is, else None."""
    while isinstance(node, sge.Paren):
        node = node.this
    if isinstance(node, sge.Literal) and node.is_int and node.this in ("0", "1"):
        return int(node.this)
    return None


def _rtrim(lf: Any, e: E) -> Any:
    """`rtrim(e, ' ')`: the string key F370 K1 sets for `=` and `<>`."""
    return fn("rtrim", [lf.to(e, dt.string).json, literal(" ", dt.string)], dt.string)


def _equality(lf: Any, node: sge.Expression, sub: Any, scope: Any) -> E:
    """`=` and `<>`, translated (F370):

    * of strings, `rtrim(a, ' ') = rtrim(b, ' ')` (fabric-string-pad, F370
      K1);
    * of a `bit` read as a boolean and the literal 0 or 1, the boolean or its
      `NOT` (fabric-bit, B1 to B3); any other integer beside a `bit` is
      refused;
    * otherwise the shared comparison (fabric-kleene).
    """
    sub = read_once(sub)
    a, b = sub(node.this), sub(node.expression)
    ne = isinstance(node, sge.NEQ)
    if any(x.type.is_boolean() for x in (a, b)):
        for x, other in ((a, node.expression), (b, node.this)):
            if x.type.is_boolean() and (one := _bit_constant(other)) is not None:
                negate = ne == (one == 1)
                return E(fn("not", [x.json], dt.boolean), dt.boolean) if negate else x
        if not all(x.type.is_boolean() or x.type.is_null() for x in (a, b)):
            raise _refused(
                f"{node.sql('tsql')} compares a bit with a value other than 0 or 1, which "
                "is not read: the Warehouse converts any nonzero number to 1 (fabric-bit)",
                "BIT",
                "compare the bit with 0 or 1",
            )
    if all(x.type.is_string() or x.type.is_null() for x in (a, b)) and not all(
        x.type.is_null() for x in (a, b)
    ):
        name = "not_equal" if ne else "equal"
        return E(fn(name, [_rtrim(lf, a), _rtrim(lf, b)], dt.boolean), dt.boolean)
    return SHARED[type(node)](lf, node, sub, scope)


def _modulus(lf: Any, node: sge.Mod, sub: Any, scope: Any) -> E:
    """Integer `%`: the portable profile's truncating remainder, with a raise at
    `MIN % -1` in the plan, where the portable semantics gives 0
    (fabric-int-modulus, F371 M1 and M2)."""
    return modulus(lf, node, sub, scope, min_raises=True)


def _divide(lf: Any, node: sge.Div, sub: Any, scope: Any) -> E:
    """`/` of `int` and `bigint`: the portable profile's `divide`, which truncates toward zero and
    raises by zero and at `MIN / -1`, as the Warehouse does
    (fabric-int-divide). SQLGlot marks T-SQL's `/` typed, its operands'
    type, which the shared `/` refuses as another dialect's."""
    sub = read_once(sub)
    a, b = sub(node.this), sub(node.expression)
    if not all(x.type.is_int32() or x.type.is_int64() or x.type.is_null() for x in (a, b)):
        raise _refused(
            f"{node.sql('tsql')} divides {a.type} by {b.type}, which is not read: "
            "the lift reads / of int and bigint (fabric-int-divide)",
            "DIVISION",
        )
    return SHARED[sge.IntDiv](lf, node, sub, scope)


#: The refusal of `CONCAT` and `+` on strings (fabric-concat-null).
_CUT = (
    "the Warehouse cuts its result at 8,000 bytes where no argument is a varchar(max), "
    "and the lift's strings carry no declared length (fabric-concat-null)"
)


def _add(lf: Any, node: sge.Add, sub: Any, scope: Any) -> E:
    """`+`: of strings refused, naming the cut (`_CUT`); else the shared `+`."""
    sub = read_once(sub)
    if any(sub(x).type.is_string() for x in (node.this, node.expression)):
        raise _refused(f"{node.sql('tsql')} is not read: {_CUT}", "+")
    return SHARED[sge.Add](lf, node, sub, scope)


#: The T-SQL hand rules, read in place of the shared rules (F370 C1).
TRANSLATIONS: Mapping[type, Any] = {
    sge.EQ: _equality,
    sge.NEQ: _equality,
    sge.Mod: _modulus,
    sge.Div: _divide,
    sge.Add: _add,
}


#: The nodes that are conditions, and those that take conditions as operands.
_CONDITIONS = (sge.Predicate, sge.Connector, sge.Not)
_TAKES_CONDITIONS = (sge.Where, sge.Connector, sge.Not, sge.Join, sge.If)


def _outer(node: sge.Expr) -> sge.Expr | None:
    """`node`'s parent, past parentheses. A `CASE`'s `WHEN` takes its
    condition, and a `THEN` is a value."""
    parent = node.parent
    while isinstance(parent, sge.Paren):
        node, parent = parent, parent.parent
    if isinstance(parent, sge.If) and parent.this is not node:
        return parent.parent
    return parent


def _held(node: sge.Expr) -> tuple[Any, ...]:
    """The conditions `node` takes, past parentheses: a join's `ON`, the
    operands of `WHERE`, `AND`, `OR` and `NOT`."""
    if isinstance(node, sge.Join):
        held: tuple[Any, ...] = (node.args.get("on"),)
    elif isinstance(node, sge.If):
        held = (node.this,)
    else:
        held = (node.this, node.args.get("expression"))
    inner = []
    for operand in held:
        while isinstance(operand, sge.Paren):
            operand = operand.this
        inner.append(operand)
    return tuple(inner)


def _searched(tree: Any) -> Any:
    """A simple `CASE x WHEN v THEN …` as the searched `CASE WHEN x = v THEN
    …`, which the case page states it means (fabric-case), so `=` reads by its
    translation: strings by their padded key (F370 K1)."""

    def searched(node: Any) -> Any:
        if not isinstance(node, sge.Case) or node.this is None:
            return node
        ifs = [
            sge.If(this=sge.EQ(this=node.this.copy(), expression=i.this), true=i.args["true"])
            for i in node.args.get("ifs") or []
        ]
        return sge.Case(ifs=ifs, default=node.args.get("default"))

    # Children first, so a nested simple CASE is searched too (#4351, L59).
    return transform_up(tree, searched)


def _shapes_read(tree: Any) -> Any:
    """Refuse, in one walk of the tree, the shapes the rules can't see by node
    class alone:

    * a three-part name: a table of another database (F370);
    * a join other than `[INNER] JOIN` and `LEFT [OUTER] JOIN` with an `ON`
      (fabric-joins): `RIGHT`, `FULL`, `CROSS`, `APPLY`, a comma join and
      `USING` wait for a later slice;
    * a derived table, a subquery in `FROM` or `JOIN`: fabric-scalar-subquery
      covers a subquery as a value only;
    * `UNION` without `ALL`, whose keys compare strings padded
      (fabric-string-pad-keys), and a recursive CTE: fabric-union-all and
      fabric-cte cover `UNION ALL` and a CTE that names no CTE of its own;
    * `CONCAT` and `CONCAT_WS`, as `_add` refuses `+` on strings: the
      Warehouse cuts their result at 8,000 bytes where no argument is a
      `varchar(max)` (fabric-concat-null), and the lift's strings carry no
      declared length;
    * `ISNULL`, which SQLGlot reads as `COALESCE`: it takes its first
      argument's type (F371 I1 and I2), which no public fact states yet;
    * a number above 2147483647 under a minus: T-SQL reads the number as a
      `decimal` before negating it, so `-2147483648` is no `int` (#4351, L21);
    * an output alias in WHERE, GROUP BY or HAVING, which T-SQL does not
      bind there, where SQLGlot's `qualify` would (#4351, L43);
    * a condition where T-SQL takes a value, and a value where it takes a
      condition. T-SQL has no boolean type (fabric-bit), and F370 B1 to B3
      read a `bit` as a boolean only beside 0, 1 or another `bit`, so the
      lift refuses `SELECT a < b`, `(a = b) = (c = d)` and `WHERE b` on a
      `bit`.
    """
    for node in tree.walk():
        if (
            isinstance(node, sge.Neg)
            and isinstance(node.this, sge.Literal)
            and node.this.this.isdigit()
            and int(node.this.this) > 2**31 - 1
        ):
            raise _refused(
                f"{node.sql('tsql')} is a decimal in T-SQL, which reads {node.this.this} as "
                "one before the minus",
                "NUMERIC LITERAL",
                "write the int as -2147483647 - 1, or CAST the decimal",
            )
        if isinstance(node, sge.Select):
            aliases = {
                e.alias.lower()
                for e in node.expressions
                if isinstance(e, sge.Alias)
                and not (isinstance(e.this, sge.Column) and e.this.name == e.alias)
            }
            for clause in ("where", "group", "having"):
                part = node.args.get(clause)
                used = part.find_all(sge.Column) if part is not None else ()
                bad = next((c for c in used if not c.table and c.name.lower() in aliases), None)
                if bad is not None:
                    raise _refused(
                        f"{bad.name} in {clause.upper()} is an output alias, which T-SQL "
                        "does not bind there",
                        clause.upper(),
                        "repeat the expression, or select it in a subquery",
                    )
        if isinstance(node, sge.Table) and node.args.get("catalog"):
            raise _refused(
                f"{node.sql('tsql')} names another database, which is not read: name the "
                "table by its schema and name",
                "THREE-PART NAME",
            )
        if isinstance(node, sge.Join) and (
            (node.side or "").upper() not in ("", "LEFT")
            or (node.kind or "").upper() not in ("", "INNER", "OUTER")
            or node.args.get("using")
            or node.args.get("on") is None
        ):
            raise _refused(
                f"{node.sql('tsql').strip()} is not read: the lift reads [INNER] JOIN and "
                "LEFT [OUTER] JOIN with an ON (fabric-joins)",
                "JOIN",
                "write the join as JOIN or LEFT JOIN … ON",
            )
        if isinstance(node, sge.Subquery) and isinstance(node.parent, sge.From | sge.Join):
            raise _refused(
                f"{node.sql('tsql')} is a derived table, which is not read yet: "
                "fabric-scalar-subquery covers a subquery as a value only",
                "DERIVED TABLE",
                "read the table by its name, or write the step in Ibis",
            )
        if isinstance(node, sge.Union) and node.args.get("distinct") is not False:
            raise _refused(
                "UNION is not read: its keys compare strings padded, which waits for a "
                "later slice (fabric-string-pad-keys)",
                "UNION",
                "write UNION ALL",
            )
        if isinstance(node, sge.CTE) and _recursive(node):
            raise _refused(
                f"the CTE {node.alias} reads itself, which is not read (fabric-cte)",
                "RECURSIVE CTE",
            )
        if isinstance(node, sge.Concat | sge.ConcatWs):
            raise _refused(f"{node.sql('tsql')} is not read: {_CUT}", "CONCAT")
        if isinstance(node, sge.Coalesce) and (node.args.get("is_null") or node.args.get("is_nvl")):
            raise _refused(
                f"{node.sql('tsql')} is not read: ISNULL takes its first argument's type",
                "ISNULL",
                "write COALESCE",
            )
        if isinstance(node, _CONDITIONS) and not isinstance(_outer(node), _TAKES_CONDITIONS):
            raise _refused(
                f"{node.sql('tsql')} is a condition where T-SQL takes a value: it has no "
                "boolean values",
                "CONDITION",
                "select a bit column, or filter the rows with WHERE",
            )
        if isinstance(node, _TAKES_CONDITIONS):
            for inner in _held(node):
                if inner is not None and not isinstance(inner, _CONDITIONS):
                    raise _refused(
                        f"{inner.sql('tsql')} is a value where T-SQL takes a condition",
                        "CONDITION",
                        "compare a bit with 1: WHERE b = 1",
                    )
    return tree


def _recursive(cte: sge.CTE) -> bool:
    """Whether `cte` names itself in its body."""
    name = cte.alias_or_name
    return any(not t.db and t.name == name for t in cte.this.find_all(sge.Table))


#: The pass-through types: a column of each is read as the value it holds.
def _carried(t: Any) -> bool:
    return (
        t.is_integer()
        or t.is_string()
        or t.is_boolean()
        or t.is_decimal()
        or t.is_date()
        or t.is_timestamp()
        or t.is_null()
    )


#: The arithmetic the lift reads, of integers only.
_ARITHMETIC = frozenset({"Add", "Sub", "Mul", "Div", "Mod"})
_COMPARISONS = frozenset({"EQ", "NEQ", "LT", "LTE", "GT", "GTE"})


def values(construct: str, operands: Sequence[Any], result: Any) -> bool:
    """The signatures the lift reads T-SQL at.

    * A column, an alias or parentheses of any type the Warehouse maps
      (`_carried`), read as it is, and `IS [NOT] NULL` of one.
    * An integer literal within `int`'s range, a string literal and NULL: T-SQL
      types an integer constant past `int`'s range as a decimal
      (fabric-int-arith), and the lift as a `BIGINT`.
    * `+`, `-`, `*`, `/` and `%` of integers whose result is an `int` or a
      `bigint` (fabric-int-arith); a narrower result, the lift's typing of a
      literal or of a `smallint`, is refused. Negation at any width.
    * Comparisons of integers, and `=` and `<>` of strings and of booleans
      (`TRANSLATIONS`).
    """
    if construct in ("Column", "Alias", "Paren", "Is", "Not"):
        # `NOT` reads `x IS NOT NULL` of an `x` of any of them.
        return all(_carried(t) for t in [*operands, result])
    if construct == "Literal":
        return result.is_int8() or result.is_int16() or result.is_int32() or result.is_string()
    if construct == "Null":
        return True
    if construct in _ARITHMETIC:
        ints = all(t.is_integer() or t.is_null() for t in operands)
        return ints and (result.is_int32() or result.is_int64())
    if construct == "Neg":
        return result.is_integer()
    if construct == "Union":
        # fabric-union-all: each column at its branches' common type. `UNION`
        # without `ALL` compares rows, which `_shapes_read` refuses.
        return all(_carried(t) for t in [*operands, result])
    if construct in ("Case", "If"):
        # fabric-case: its value at the results' common type, which `coerces`
        # limits to integers widening.
        return all(_carried(t) for t in [*operands, result])
    if construct == "Subquery":
        # fabric-scalar-subquery: its one value, as it is.
        return all(_carried(t) for t in [*operands, result])
    if construct in ("Max", "Min", "Coalesce"):
        # fabric-min-max, fabric-coalesce-type: integers, at the widest
        # operand's type.
        return all(t.is_integer() or t.is_null() for t in [*operands, result])
    if construct in _COMPARISONS:
        if all(t.is_integer() or t.is_null() for t in operands):
            return True
        # `_equality` has read these: strings by their key, and a boolean beside
        # another or beside the literal 0 or 1.
        strings = all(t.is_string() or t.is_null() for t in operands)
        bits = any(t.is_boolean() for t in operands)
        return construct in ("EQ", "NEQ") and (strings or bits)
    return all(t.is_boolean() or t.is_null() for t in [*operands, result])


def coerces(source: Any, target: Any) -> bool:
    """The conversions the Warehouse makes where the text says none that the
    lift reads: a narrower integer to a wider one, by type precedence
    (fabric-int-arith)."""
    return source.is_integer() and target.is_integer() and source.nbytes <= target.nbytes


def orders(t: Any) -> bool:
    """The types whose order a Fabric fact states: integers. String order waits
    for slice 3 (fabric-string-pad, F371 O4)."""
    return t.is_integer()


@functools.cache
def tsql() -> Surface:
    """T-SQL as the lift reads it, under the portable semantics only (F370 C4)."""
    return Surface(
        "tsql",
        "Fabric Warehouse",
        PORTABLE,
        null_ordering="nulls_are_small",  # fabric-null-order
        types=MSSQLType,
        catalog="warehouse",
        db="dbo",
        rules=RULES,
        syntax=SYNTAX,
        values=values,
        coerces=coerces,
        orders=orders,
        case_sensitive=True,
        where_aliases=False,
        loose=IS_PREDICATES,
        rewrites=(_searched, _shapes_read),
        translations=TRANSLATIONS,
        issue=ISSUE,
    )


def lift_tsql(query: str, schemas: Mapping[str, Any], semantics: str = "portable") -> Lifted:
    """T-SQL `query` lifted to a plan over the Ibis schemas `schemas` (by table
    name: `Reporting.OrderSummary`), whose reference value is what the Fabric
    Warehouse computes.

    Raises:
        Unsupported: The query reads a construct no Fabric fact covers yet,
            naming it and #3016.
        ValueError: `semantics` is not `"portable"`.
    """
    if (statements := preamble.script(query)) is not None:
        query = preamble.read(statements, schemas)
    return lift(query, schemas, semantics, surface=tsql())
