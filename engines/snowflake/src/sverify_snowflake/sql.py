"""Snowflake's SQL to Substrait plans, through sverify's lift (#3262).

`snowflake_sql` is Snowflake's `Surface`: the lift reads the text with SQLGlot's
`snowflake` dialect and takes every rule of the dialect from here. `RULES` lists the
constructs it reads, each with the id of the entry that states what Snowflake
computes for it. Every other construct is refused by name, and so is a listed one at
types `values` doesn't admit.

Where Snowflake reads a text otherwise than SQLGlot or the shared lift do, the text is
refused (`_check_ctes`, `_check_coalesce`) or translated (`_bind_aliases`,
`_mark_window_keys`, `_compare_cases`, `TRANSLATIONS`). A number is the
decimal it is, an integer type a `NUMBER(38,0)`. A table may have columns of types the
front-end doesn't read: the plan keeps their places, and a use is refused (`_column`).
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime
import functools
import itertools
import re
from collections.abc import Iterator, Mapping, Sequence
from decimal import Decimal
from typing import Any, ClassVar

import ibis
import ibis.expr.datatypes as dt
import sqlglot
import sqlglot.expressions as sge
from sqlglot.dialects.snowflake import Snowflake
from sqlglot.errors import SqlglotError
from sqlglot.parser import IsPredicatePrecedence
from sqlglot.parsers.snowflake import SnowflakeParser
from sqlglot.tokens import TokenType

from sverify.engines import Lifted
from sverify.sql_lift import (
    IS_PREDICATES,
    OVER,
    E,
    Profile,
    SqlUnsupported,
    Surface,
    fn,
    lift,
    literal,
    parse_schemas,
    read_once,
)
from sverify.sql_lift import RULES as SHARED
from sverify_snowflake import SnowflakeType, Unread, opaque, reads

__all__ = ["RULES", "lift_snowflake", "snowflake_sql"]

#: The issue a refusal of a construct the lift doesn't read yet names.
ISSUE = 3262

#: The most digits a `NUMBER` has.
MAX_DIGITS = 38

#: The most digits after the point a product has, unless a factor has more.
PRODUCT_SCALE = 12
#: The digits after the point that a quotient is read to: 6 more than the dividend has.
QUOTIENT_SCALE = 12
#: The most divisions the lift reads one in the divisor of the next.
MAX_DIVISOR_DEPTH = 3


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
    # The window functions, and the aggregates over a window (`_check_windows`)
    "Qualify": "sf-ev-051",
    "Window": "sf-ev-051",
    "RowNumber": "sf-ev-035",
    "Rank": "sf-ev-035",
    "DenseRank": "sf-ev-035",
    "FirstValue": "sf-ev-046",
    "LastValue": "sf-ev-046",
    "WindowSpec": "sf-ev-046",
    "Lag": "sf-ev-046",
    "Lead": "sf-ev-046",
    # Values
    # A number; the escapes of a string are in sf-ev-073 (`_unescaped`)
    "Literal": "sf-ev-058",
    "Null": "sf-ev-052",
    "Boolean": "sf-ev-053",
    "Neg": "sf-ev-019",
    "Abs": "sf-ev-019",
    # Arithmetic of numbers (`_arithmetic`)
    "Add": "sf-ev-058",
    "Sub": "sf-ev-058",
    "Mul": "sf-ev-058",
    # `/`, and with it `DIV0`, SQLGlot's `If` around a `Div` (`_divide`), and `AVG`
    # (`_check_avg`)
    "Div": "sf-ev-020",
    "Greatest": "sf-ev-006",
    "Least": "sf-ev-006",
    # `DATEADD` of a constant number of days to a date (`_date_add`)
    "DateAdd": "sf-ev-010",
    # `ROUND` of a decimal to a constant number of places (`_round`)
    "Round": "sf-ev-011",
    # The parts of `PARTS`, and `DATE_TRUNC`, SQLGlot's `DateTrunc` of a written DATE and
    # `TimestampTrunc` of anything else (`_date_trunc`)
    "Year": "sf-ev-062",
    "Month": "sf-ev-062",
    "Day": "sf-ev-062",
    "DayOfYear": "sf-ev-062",
    "DayOfWeekIso": "sf-ev-062",
    # `WEEK_START` and `WEEK_OF_YEAR_POLICY` change the first two, and are in `ASSUMES`.
    "DayOfWeek": "sf-ev-062",
    "Week": "sf-ev-062",
    "WeekOfYear": "sf-ev-062",
    "Quarter": "sf-ev-062",
    "Hour": "sf-ev-062",
    "Minute": "sf-ev-062",
    "Second": "sf-ev-062",
    # `DATE_PART` and `EXTRACT`, read as the part's function; `TO_DATE` and `DATE`, as a cast
    # (`_check_dates`)
    "Extract": "sf-ev-072",
    "TsOrDsToDate": "sf-ev-057",
    "DateTrunc": "sf-ev-062",
    "TimestampTrunc": "sf-ev-062",
    # `DATEDIFF` in days (`_date_diff`)
    "DateDiff": "sf-ev-064",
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
    # `IS [NOT] DISTINCT FROM`, and `EQUAL_NULL` (`_check_text`)
    "NullSafeEQ": "sf-ev-071",
    "NullSafeNEQ": "sf-ev-071",
    "EqualNull": "sf-ev-071",
    # `IFF` and `ZEROIFNULL` are SQLGlot's `If`, `NVL` and `IFNULL` its `Coalesce`
    "Case": "sf-ev-052",
    "If": "sf-ev-052",
    "Coalesce": "sf-ev-052",
    "Nullif": "sf-ev-052",
    "Cast": "sf-ev-057",
    "DPipe": "sf-ev-006",
    "Trim": "sf-ev-061",
    # The entry states the type of the result and the value on NULL. It doesn't state that
    # they raise on no input: that comes with the table of the case mapping. Until then no
    # construct that turns an error into a value (`TRY_CAST`) may read them (ruling 641 B).
    "Upper": "sf-ev-003",
    "Lower": "sf-ev-003",
    # `CONCAT` and `CONCAT_WS` are read as `||` (`_check_text_functions`)
    "Length": "sf-ev-061",
    "Substring": "sf-ev-040",
    "Like": "sf-ev-024",
    "Contains": "sf-ev-024",
    "StartsWith": "sf-ev-024",
    "EndsWith": "sf-ev-024",
    "MD5": "sf-ev-063",
    "SHA2": "sf-ev-063",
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

#: The clock's types, for one value per statement (sf-ev-009). `CURRENT_TIMESTAMP`, with
#: its other names `GETDATE()`, `LOCALTIMESTAMP` and `SYSTIMESTAMP()`, is a `TIMESTAMP_LTZ`,
#: which the front-end doesn't read: an opaque column that a SELECT may only give as an
#: output (ruling 632). `SYSDATE()` is a clock of another type and is refused.
CONTEXT_TYPES: Mapping[str, Any] = {
    "now": Unread(listed="TIMESTAMP_LTZ(9)"),
    "today": dt.date,
}
#: The input that holds them, `sverify_context`, in the upper case of an unquoted name.
CLOCK_TABLE = "SVERIFY_CONTEXT"

#: The predicates that bind looser than a comparison, which SQLGlot binds tighter:
#: written beside one without parentheses, they are refused.
LOOSE = IS_PREDICATES | {"In", "Between", "Like", "ILike", "RegexpLike"}

#: The units `DATE_TRUNC` is read to: of a date a month or a week, of a timestamp the others
#: and a month.
TRUNC_UNITS = ("YEAR", "QUARTER", "MONTH", "WEEK", "DAY", "HOUR", "MINUTE", "SECOND")
#: The date parts that are read: of a date or a timestamp, and of a timestamp only.
PARTS = (sge.Year, sge.Month, sge.Day, sge.DayOfYear, sge.DayOfWeekIso)
#: The parts read of a DATE alone: `DAYOFWEEK`, `WEEK` and `WEEKISO`.
WEEK_PARTS = (sge.DayOfWeek, sge.Week, sge.WeekOfYear)
TIMESTAMP_PARTS = (sge.Quarter, sge.Hour, sge.Minute, sge.Second)
#: The names `DATE_PART` and `EXTRACT` take for these parts, as Snowflake's page on date and
#: time functions lists them.
PART_NAMES = {
    name: part
    for part, names in {
        sge.Year: "YEAR Y YY YYY YYYY YR YEARS YRS",
        sge.Month: "MONTH MM MON MONS MONTHS",
        sge.Day: "DAY D DD DAYS DAYOFMONTH",
        sge.DayOfWeek: "DAYOFWEEK WEEKDAY DOW DW",
        sge.DayOfWeekIso: "DAYOFWEEK_ISO DAYOFWEEKISO WEEKDAY_ISO DOW_ISO DW_ISO",
        sge.DayOfYear: "DAYOFYEAR YEARDAY DOY DY",
        sge.Week: "WEEK W WK WEEKOFYEAR WOY WY",
        sge.WeekOfYear: "WEEK_ISO WEEKISO WEEKOFYEARISO WEEKOFYEAR_ISO",
        sge.Quarter: "QUARTER Q QTR QTRS QUARTERS",
        sge.Hour: "HOUR H HH HR HOURS HRS",
        sge.Minute: "MINUTE M MI MIN MINUTES MINS",
        sge.Second: "SECOND S SEC SECONDS SECS",
    }.items()
    for name in names.split()
}

_EQUALITY = (sge.EQ, sge.NEQ)
_NULL_SAFE = (sge.NullSafeEQ, sge.NullSafeNEQ)
_ORDER = (sge.LT, sge.LTE, sge.GT, sge.GTE)
_COMPARED = frozenset({"EQ", "NEQ", "LT", "LTE", "GT", "GTE", "In", "Between", "Nullif"})
_COMPARED |= {"NullSafeEQ", "NullSafeNEQ"}


def _sql(node: Any) -> str:
    """`node` in Snowflake's SQL, a function by the name the query gives it: SQLGlot writes
    `LEN` as `LENGTH`."""
    text = node.sql(dialect="snowflake")
    name = node.meta.get("spelled")
    return re.sub(r"^\w+(?=\()", name, text) if name else text


def _refuse(what: str, hint: str, construct: str, sql: str | None = None) -> SqlUnsupported:
    return SqlUnsupported(what, hint=hint, issue=ISSUE, construct=construct, sql=sql)


# -- names --------------------------------------------------------------------


def _name(identifier: Any) -> str:
    """An identifier as Snowflake resolves it: a quoted one as written, an unquoted one
    in upper case."""
    if isinstance(identifier, sge.Identifier) and identifier.quoted:
        return identifier.name
    return (identifier if isinstance(identifier, str) else identifier.name).upper()


def _fold_names(tree: Any) -> Any:
    """Write each quoted name in upper case, as the lift holds names: `lift_snowflake` gives
    an output column its own spelling back. That merges no two names, since two that differ
    only in case, `"id"` beside `id`, are refused here: they are two names to Snowflake.
    A name listed in lower case stands for the one a query has, `"id"` or `ID`; one listed
    in both cases, `Id`, only for `"Id"`."""
    tables = list(tree.find_all(sge.Table))
    schemas = parse_schemas()
    columns: dict[str, set[str]] = {}
    for table, schema in schemas.items():
        if not any(_reads(n, table) for n in tables):
            continue
        seen: dict[str, str] = {}
        for c in schema:
            columns.setdefault(c.upper(), set()).add(c)
            if (other := seen.setdefault(c.upper(), c)) != c:
                raise _refuse(
                    f"the columns {other} and {c} of {table} differ only in case",
                    "rename one of them",
                    "COLUMN",
                )
    listed = {folded: set(names) for folded, names in columns.items()}
    # `lift_snowflake` gives the tables' names in upper case, however the caller lists them.
    for part in {p for t in schemas for p in t.upper().split(".")}:
        listed.setdefault(part, set()).add(part)
    written: dict[str, set[str]] = {}
    for i in tree.find_all(sge.Identifier):
        written.setdefault(i.name.upper(), set()).add(_name(i))
    for folded, names in written.items():
        for name in sorted(names - {folded}):
            if others := sorted((names | listed.get(folded, set())) - {name}):
                raise _refuse(
                    f'the quoted name "{name}" and the name {others[0]} differ only in case, '
                    "and are two names in Snowflake",
                    f'write "{others[0]}" if that one is meant',
                    "IDENTIFIER",
                )
        _one_spelling(columns.get(folded, set()))
        mixed = {c for c in columns.get(folded, ()) if c not in (folded, c.lower())}
        for c in sorted(mixed - names):
            raise _refuse(
                f"the name {folded} and the listed column {c} differ only in case, "
                "and are two names in Snowflake",
                f'write "{c}" if that one is meant, or list the column as {folded}',
                "IDENTIFIER",
            )
    if any(str(j.args.get("method") or "").upper() == "NATURAL" for j in tree.find_all(sge.Join)):
        for spelled in columns.values():
            _one_spelling(spelled)
    for i in tree.find_all(sge.Identifier):
        if i.quoted:
            i.set("this", i.name.upper())
    return tree


def _one_spelling(columns: set[str]) -> None:
    """Refuse a name that two tables list in different cases: they are two names."""
    if len(columns) > 1:
        one, other = sorted(columns)[:2]
        raise _refuse(
            f"the tables' columns {one} and {other} differ only in case, "
            "and are two names in Snowflake",
            "list each column with the name Snowflake shows",
            "COLUMN",
        )


def _quoted(query: str) -> dict[str, str]:
    """The quoted names of `query` that aren't in upper case, by their upper-case form."""
    if '"' not in query:
        return {}
    try:
        tree = sqlglot.parse_one(query, read="snowflake")
    except SqlglotError:
        return {}  # the lift says why
    names = {i.name for i in tree.find_all(sge.Identifier) if i.quoted}
    return {n.upper(): n for n in names if n != n.upper()}


def _spelled(lifted: Lifted, names: Mapping[str, str]) -> Lifted:
    """`lifted` with the output columns under the names `names` gives them."""
    if not names:
        return lifted
    schema = ibis.schema({names.get(c, c): t for c, t in lifted.schema.items()})
    relations = [
        {"root": {**r["root"], "names": [names.get(c, c) for c in r["root"]["names"]]}}
        if "root" in r
        else r
        for r in lifted.plan["relations"]
    ]
    plan = {**lifted.plan, "relations": relations}
    return dataclasses.replace(lifted, plan=plan, schema=schema)


def _fold_aliases(tree: Any) -> Any:
    """Write each unquoted alias in upper case, the name Snowflake gives the column: the
    lift names an output column as its alias is written."""
    for node in tree.find_all(sge.Alias, sge.TableAlias):
        for i in [node.args.get("alias")] if isinstance(node, sge.Alias) else node.columns:
            if isinstance(i, sge.Identifier):
                i.set("this", _name(i))
    return tree


def _check_ctes(tree: Any) -> Any:
    """Refuse a CTE inside a query whose WITH, or one around it, defines the same name:
    Snowflake reads the outer one there, where the standard and SQLGlot read the inner
    one. Refuse a CTE that reads a table of its own name, or of a later CTE's."""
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
        names = [_name(c.args["alias"].this) for c in with_.expressions]
        for i, cte in enumerate(with_.expressions):
            name = names[i]
            if name in outer:
                raise _refuse(
                    f"the CTE {name} is defined inside a query that already has a CTE {name}: "
                    "Snowflake reads the outer one, the SQL standard the inner one",
                    "give the inner CTE another name",
                    "WITH",
                )
            for t in cte.this.find_all(sge.Table):
                bare = isinstance(t.this, sge.Identifier) and not t.args.get("db")
                if bare and _name(t.this) in names[i + 1 :]:
                    raise _refuse(
                        f"the CTE {name} reads {_name(t.this)}, a table or a CTE defined after it",
                        "give the later CTE another name, or qualify the table with its schema",
                        "WITH",
                    )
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

#: What an argument of `COALESCE` after the first may hold: it can't raise. Of `UPPER` and
#: `LOWER` that isn't stated. If one raises, the statement fails and stores no row, and
#: `case_mapping` stays open in the report (ruling 641 B2).
_NEVER_RAISES = (
    *(sge.Column, sge.Identifier, sge.Literal, sge.Null, sge.Boolean, sge.Paren),
    *(sge.Coalesce, sge.DataType, sge.Neg, sge.DPipe, sge.Trim, sge.Upper, sge.Lower),
    *(sge.Abs, sge.CurrentDate, sge.DataTypeParam),
)


def _never_raises(node: Any) -> bool:
    """Whether evaluating `node`, whose own operands are looked at apart, never raises: a
    construct of `_NEVER_RAISES`, a cast to text, and a cast of NULL or of a constant that
    fits its type."""
    if not isinstance(node, sge.Cast):
        return isinstance(node, _NEVER_RAISES)
    if node.args.get("safe"):
        return False
    x = node.this.unnest()
    if _is_text(node.to) or isinstance(x, sge.Null):
        return True
    if not (isinstance(x, sge.Literal) and x.is_string):
        return False
    if node.to.is_type("date"):
        return _is_date(x.name)
    return (length := _length(node.to)) is not None and len(x.name) <= length


def _check_coalesce(tree: Any) -> Any:
    """Refuse a `COALESCE`, `NVL` or `IFNULL` with an argument after the first that may
    raise: Snowflake evaluates it where an earlier one has a value, so `COALESCE(x, 1 / y)`
    raises for `y = 0` whatever `x` is. Refuse one of a single argument, which Snowflake
    rejects."""
    for node in tree.find_all(sge.Coalesce):
        if not node.expressions:
            raise _refuse(
                f"{_sql(node)} has one argument, which Snowflake rejects",
                "write the argument alone",
                "COALESCE",
                sql=_sql(node),
            )
        for arg in node.expressions:
            for n in arg.walk():
                if not _never_raises(n):
                    raise _refuse(
                        f"{_sql(node)}: Snowflake evaluates {_sql(arg)} also where an earlier "
                        "argument has a value, and it may raise there",
                        "write CASE WHEN x IS NOT NULL THEN x ELSE … END, which evaluates only "
                        "the branch it takes",
                        "COALESCE",
                        sql=_sql(node),
                    )
    return tree


def _is_text(t: Any) -> bool:
    """Whether `t` is text of any length: `VARCHAR`, `STRING` or `TEXT` with no length."""
    return t.is_type("varchar", "text") and not t.expressions


def _joined(parts: Sequence[Any]) -> Any:
    """The texts `parts`, joined by `||`."""
    return functools.reduce(
        lambda a, b: sge.DPipe(this=a, expression=b, safe=True),
        [sge.Paren(this=p.copy()) for p in parts],
    )


def _check_text_functions(tree: Any) -> Any:
    """Read `CONCAT(a, b)` as `a || b` and `CONCAT_WS(s, a, b)` as `a || s || b`: both are
    NULL where a value is. Take the marks of Snowflake's dialect from `LENGTH` and `SUBSTR`,
    whose start 0 is 1, and read `SHA2(x)` as `SHA2(x, 256)`. Refuse arithmetic without
    parentheses beside `||`, whose grouping is SQLGlot's and not known to be Snowflake's."""
    for node in tree.find_all(sge.DPipe):
        for side in (node.this, node.expression):
            if isinstance(side, sge.Add | sge.Sub | sge.Mul | sge.Div | sge.Mod):
                raise _refuse(
                    f"{_sql(node)}: arithmetic beside || is read in parentheses only",
                    f"write ({_sql(side)})",
                    "||",
                    sql=_sql(node),
                )
    for node in reversed(list(tree.find_all(sge.Concat, sge.ConcatWs))):  # inner ones first
        parts = node.expressions
        if isinstance(node, sge.ConcatWs):
            sep, *parts = parts
            if not (isinstance(sep, sge.Literal) and sep.is_string):
                raise _refuse(
                    f"{_sql(node)}: the separator of CONCAT_WS is read as a constant only",
                    "write it as a text in quotes",
                    "CONCAT_WS",
                    sql=_sql(node),
                )
            parts = [p for part in parts for p in (sep, part)][1:]
        if len(parts) < 2:
            raise _refuse(
                f"{_sql(node)} joins one value, which is not read in Snowflake SQL yet",
                "write the value alone",
                "CONCAT",
                sql=_sql(node),
            )
        node.replace(sge.Paren(this=_joined(parts)))
    for node in tree.find_all(sge.Length):
        node.set("binary", None)  # `LENGTH` of a BINARY: `values` reads of a text only
    for node in tree.find_all(sge.Substring):
        node.set("zero_start", None)
        start = node.args.get("start")
        zero = (
            isinstance(start, sge.Literal) and not start.is_string and start.this.strip("0") == ""
        )
        if zero:
            node.set("start", sge.Literal.number(1))
        if isinstance(start, sge.Neg):
            raise _refuse(
                f"{_sql(node)}: SUBSTR from the end is not read in Snowflake SQL yet",
                "compute it in Ibis",
                "SUBSTR",
                sql=_sql(node),
            )
        for key in ("start", "length"):
            if (n := node.args.get(key)) is None:
                continue
            whole = isinstance(n, sge.Literal) and not n.is_string and n.this.isdigit()
            if not (whole and int(n.this) < 2**31):
                raise _refuse(
                    f"{_sql(node)}: the start and the length of SUBSTR are read as constant whole "
                    "numbers below 2^31 only, and the length not below 0",
                    "write numbers, such as SUBSTR(x, 1, 3)",
                    "SUBSTR",
                    sql=_sql(node),
                )
    for node in tree.find_all(sge.SHA2):
        if node.args.get("length") is None:
            node.set("length", sge.Literal.number(256))
    return tree


def _check_date_add(tree: Any) -> Any:
    """Read `DATEADD` of days only, and take the unit away: it is no value."""
    for node in tree.find_all(sge.DateAdd):
        unit = node.args.get("unit")
        if unit is None or unit.name.upper() != "DAY":
            raise _refuse(
                f"{_sql(node)}: DATEADD is read of days only in Snowflake SQL so far",
                "compute it in Ibis",
                "DATEADD",
                sql=_sql(node),
            )
        node.set("unit", None)
    return tree


def _is_zero(e: Any, divisor: Any) -> bool:
    """Whether `e` is `divisor = 0`, or that or something else."""
    e = e.unnest()
    if isinstance(e, sge.Or):
        return _is_zero(e.this, divisor) or _is_zero(e.expression, divisor)
    zero = isinstance(e, sge.EQ) and isinstance(e.expression, sge.Literal)
    return zero and e.expression.this == "0" and e.this.unnest() == divisor


def _check_division(tree: Any) -> Any:
    """Refuse `DIV0NULL`, and mark each quotient whose divisor the SQL keeps from being 0:
    `a / NULLIF(b, 0)`, and the ELSE of `b = 0`, a branch Snowflake takes only where it isn't
    (`_divide`). `DIV0` is SQLGlot's `IFF(b = 0 AND a IS NOT NULL, 0, a / b)`: the plan
    raises for a NULL divided by 0, and proves nothing where it can't rule that out."""
    for node in tree.find_all(sge.Div):
        divisor = node.expression.unnest()
        by = divisor.expression if isinstance(divisor, sge.Nullif) else None
        child = node
        while isinstance(child.parent, sge.Paren):
            child = child.parent
        around = child.parent
        whens = []
        if isinstance(around, sge.If) and child.arg_key == "false":
            whens = [around.this]
            # Snowflake's own `/` has `typed`; the one that SQLGlot writes for a function hasn't.
            if node.args.get("typed") is None and isinstance(around.this, sge.Or):
                raise _refuse(
                    "DIV0NULL is not read in Snowflake SQL yet",
                    "write DIV0(a, b), or CASE WHEN b = 0 OR b IS NULL THEN 0 ELSE a / b END",
                    "DIV0NULL",
                )
        elif isinstance(around, sge.Case) and child.arg_key == "default" and not around.this:
            whens = [w.this for w in around.args["ifs"]]
        if (isinstance(by, sge.Literal) and by.this == "0") or any(
            _is_zero(w, divisor) for w in whens
        ):
            node.meta[_NOT_ZERO] = True
    return tree


#: The marks of a `Div` whose divisor isn't 0, and of the one `_check_avg` writes for an `AVG`.
_NOT_ZERO = "snowflake_not_zero"
_AVG = "snowflake_avg"


def _check_avg(tree: Any) -> Any:
    """Write `AVG(x)` as `SUM(x) / COUNT(x)`: the exact sum, divided at the scale and to the
    type that `/` has too, and NULL without values, where the sum is (`_divide`)."""
    for node in list(tree.find_all(sge.Avg)):
        if isinstance(node.parent, sge.Window):
            raise _refuse(
                f"{_sql(node)} over a window is not read in Snowflake SQL yet",
                "compute it in Ibis",
                "WINDOW",
                sql=_sql(node),
            )
        x = node.this
        mean = sge.Div(this=sge.Sum(this=x.copy()), expression=sge.Count(this=x.copy()))
        mean.meta[_AVG] = True
        node.replace(mean)
    return tree


def _check_dates(tree: Any) -> Any:
    """Read `EXTRACT` and `DATE_PART` as the part's own function, and `TO_DATE` and `DATE`
    as a cast. Refuse `DATEDIFF` in another unit than days, and `DATE_TRUNC` to a unit that
    `TRUNC_UNITS` hasn't. Take SQLGlot's marks of the two functions away, and write the unit
    as a text, which has no meaning of its own."""
    for node in list(tree.find_all(sge.Extract)):
        if (part := PART_NAMES.get(node.this.name.upper())) is None:
            raise _refuse(
                f"{_sql(node)}: this date part is not read in Snowflake SQL yet",
                "compute it in Ibis",
                "DATE_PART",
                sql=_sql(node),
            )
        node.replace(part(this=node.expression))
    for node in list(tree.find_all(sge.TsOrDsToDate)):
        if node.args.get("format") is not None or node.args.get("safe"):
            raise _refuse(
                f"{_sql(node)}: a format and TRY_TO_DATE are not read in Snowflake SQL yet",
                "write the date as YYYY-MM-DD, or a DATE column",
                "TO_DATE",
            )
        node.replace(sge.Cast(this=node.this, to=sge.DataType.build("date")))
    for node in tree.find_all(sge.DateDiff, sge.DateTrunc, sge.TimestampTrunc):
        unit = node.args.get("unit")
        name = unit.name.upper() if isinstance(unit, sge.Var | sge.Literal) else ""
        node.set("unit", sge.Literal.string(name))
        if isinstance(node, sge.DateDiff):
            node.set("date_part_boundary", None)
            if name != "DAY":
                raise _refuse(
                    f"{_sql(node)}: DATEDIFF is read in days only in Snowflake SQL so far",
                    "compute it in Ibis",
                    "DATEDIFF",
                    sql=_sql(node),
                )
            continue
        node.set("input_type_preserved", None)
        if name not in TRUNC_UNITS:
            raise _refuse(
                f"{_sql(node)}: DATE_TRUNC is read to one of {', '.join(TRUNC_UNITS)} only in "
                "Snowflake SQL so far",
                "compute it in Ibis",
                "DATE_TRUNC",
                sql=_sql(node),
            )
    return tree


def _check_round(tree: Any) -> Any:
    """Refuse `ROUND` with a rounding mode, and take SQLGlot's mark of Snowflake's `ROUND`
    away: it is about a number of places with a fraction, which `_round` refuses."""
    for node in tree.find_all(sge.Round):
        if node.args.get("truncate") is not None:
            raise _refuse(
                f"{_sql(node)}: ROUND with a rounding mode is not read in Snowflake SQL yet",
                "leave the mode out to round half away from zero",
                "ROUND",
                sql=_sql(node),
            )
        node.set("casts_non_integer_decimals", None)
    return tree


#: The window functions that need an ORDER BY and take no frame here.
_RANKED = (sge.RowNumber, sge.Rank, sge.DenseRank, sge.Lag, sge.Lead)
#: The aggregates read over a window.
_WINDOWED = (sge.Count, sge.Sum, sge.Min, sge.Max)


def _check_windows(tree: Any) -> Any:
    """Read the functions of `_RANKED`, and `FIRST_VALUE` and `LAST_VALUE`, with an ORDER BY,
    the aggregates of `_WINDOWED` with one or without, and `ROWS` frames. Without a frame,
    `SUM` and `COUNT` take the rows up to the current one and its peers, as the shared lift
    does, and `FIRST_VALUE` and `LAST_VALUE` the whole partition, which SQLGlot's dialect
    writes into the tree. Read `QUALIFY` only beside a window function, without which
    Snowflake rejects it."""
    for w in tree.find_all(sge.Window):
        f, spec, ordered = w.this, w.args.get("spec"), w.args.get("order") is not None
        picks = isinstance(f, sge.FirstValue | sge.LastValue)
        if not (picks or isinstance(f, (*_RANKED, *_WINDOWED))):
            raise _refuse(
                f"{_sql(f)} over a window is not read in Snowflake SQL yet",
                "compute it in Ibis",
                "WINDOW",
                sql=_sql(f),
            )
        if w.args.get("alias") is not None:
            raise _refuse(
                f"{_sql(w)}: a named window is not read in Snowflake SQL yet",
                "write the PARTITION BY and ORDER BY in the OVER (…)",
                "WINDOW",
                sql=_sql(w),
            )
        if not ordered and (picks or isinstance(f, _RANKED)):
            raise _refuse(
                f"{_sql(f)} has no ORDER BY in its window, which is not read in Snowflake SQL",
                "add one to the OVER (…)",
                "WINDOW",
                sql=_sql(f),
            )
        if spec is not None:
            if isinstance(f, _RANKED) or not ordered:
                raise _refuse(
                    f"{_sql(w)}: a frame is not read here in Snowflake SQL yet",
                    "leave the frame out" if ordered else "add an ORDER BY to the OVER (…)",
                    "WINDOW FRAME",
                    sql=_sql(w),
                )
            if (spec.args.get("kind") or "").upper() != "ROWS":
                raise _refuse(
                    f"{_sql(w)}: a RANGE frame is not read in Snowflake SQL yet",
                    "write a ROWS frame",
                    "WINDOW FRAME",
                    sql=_sql(w),
                )
        elif ordered and isinstance(f, sge.Min | sge.Max):
            raise _refuse(
                f"{_sql(w)} has an ORDER BY and no frame, which is not read in Snowflake SQL yet",
                "write the frame, such as ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW",
                "WINDOW FRAME",
                sql=_sql(w),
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
        order = w.args.get("order")
        for key in order.expressions if order is not None else ():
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
    Snowflake doesn't have. Read `EQUAL_NULL(a, b)` as `a IS NOT DISTINCT FROM b`."""
    for node in list(tree.find_all(sge.EqualNull)):
        sides = [sge.Paren(this=e) for e in (node.this, node.expression)]
        node.replace(sge.Paren(this=sge.NullSafeEQ(this=sides[0], expression=sides[1])))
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
                sql=_sql(count),
            )
    for node in tree.find_all(*_EQUALITY):
        if isinstance(node.expression, _ORDER):
            raise _refuse(
                f"{_sql(node)} chains = or <> with an order comparison",
                "put the comparison you mean first in parentheses",
                "COMPARISON",
                sql=_sql(node),
            )
    for node in tree.find_all(sge.Is):
        if not isinstance(node.expression, sge.Null):
            x, true = _sql(node.this), bool(node.expression.args.get("this"))
            text = f"{x} IS {'TRUE' if true else 'FALSE'}"
            raise _refuse(
                f"{text} is not read in Snowflake SQL yet",
                f"write COALESCE({x if true else f'NOT {x}'}, FALSE) for it",
                "IS",
                sql=text,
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
                sql=_sql(join),
            )
    return tree


def _unary_plus(_: Any) -> Any:
    raise _refuse("a unary + is not read in Snowflake SQL", "write the value without it", "unary +")


class _Parser(SnowflakeParser):
    """SQLGlot's parser, which drops a unary `+`: this one refuses it. Its tree is not used."""

    UNARY_PARSERS: ClassVar[dict[Any, Any]] = {
        **SnowflakeParser.UNARY_PARSERS,
        TokenType.PLUS: _unary_plus,
    }


#: What a backslash and a character stand for in a string, where that isn't the character
#: (sf-ev-073), and the forms that name a character by its code.
_ESCAPES = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "0": "\0"}
_ESCAPE = re.compile(r"\\([0-7]{3}|x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}|.)|''", re.DOTALL)


def _unescaped(text: str) -> str | None:
    """The value of the string written `text`, with its quotes. None for one with a NUL, half
    of a surrogate pair, a code past ASCII in octal or hexadecimal, or a code of too few
    digits, such as `\\u00e`, which are not read."""
    codes: list[bool] = []

    def value(m: re.Match[str]) -> str:
        if (s := m[1]) is None:
            return "'"
        if len(s) == 1:
            codes.append(s not in "ux1234567")
            return _ESCAPES.get(s, s)
        code = int(s, 8) if s[0] in "01234567" else int(s[1:], 16)
        codes.append(code < 128 or (s[0] == "u" and not 0xD800 <= code < 0xE000))
        return chr(code)

    out = _ESCAPE.sub(value, text[1:-1])
    return out if all(codes) and "\0" not in out else None


class _LooseParser(SnowflakeParser):
    """SQLGlot's parser, with `IS` binding looser than a comparison, as in standard SQL. It
    marks the parentheses that the text has, since the parser adds some of its own, around
    `n NOT BETWEEN 1 AND 2` before an `IS`."""

    IS_PREDICATE_PRECEDENCE = IsPredicatePrecedence.LOW

    def _parse_paren(self) -> Any:
        node = super()._parse_paren()
        if isinstance(node, sge.Paren):
            node.meta["written"] = True
        return node


def _check_is(query: str, tokens: Sequence[Any]) -> None:
    """Refuse `a = b IS NULL`, and `IS [NOT] DISTINCT FROM` beside a comparison, without
    parentheses. SQLGlot reads Snowflake's as `a = (b IS NULL)`, and writes the parentheses
    into its tree, so the lift's own check (`Surface.loose`) finds them there. Snowflake's
    documentation gives no precedence: a text is refused where the two readings differ in
    more than their parentheses, and where a `BETWEEN`, a `LIKE` or an `IS DISTINCT FROM`
    without parentheses is left of the `IS`, which may take the right side alone."""
    if not any(t.text.upper() in ("IS", "ISNULL", "NOTNULL", "NULL") for t in tokens):
        return
    try:
        tight, loose = (
            parser(dialect=Snowflake()).parse(list(tokens), query)
            for parser in (SnowflakeParser, _LooseParser)
        )
    except SqlglotError:  # the lift's own parse says what is wrong
        return
    for tree in loose:
        for node in tree.find_all(sge.Is, *_NULL_SAFE) if tree is not None else ():
            if (word := _open_predicate(node.this)) is not None:
                raise _refuse(
                    f"IS after {word} without parentheses is not read in Snowflake SQL yet",
                    f"write the parentheses that you mean: (a {word} …) IS NULL",
                    "IS",
                )
    tight, loose = ([_unparenthesized(t) for t in trees] for trees in (tight, loose))
    if tight != loose:
        raise _refuse(
            "IS beside a comparison without parentheses is not read in Snowflake SQL yet",
            "write the parentheses that you mean: (a = b) IS NULL, or a = (b IS NULL)",
            "IS",
        )


def _open_predicate(node: Any) -> str | None:
    """The keyword of `node`, left of an `IS`, if it is a `BETWEEN`, a `LIKE` or an
    `IS DISTINCT FROM` without parentheses of the text's. An `IN (…)` is closed on its right."""
    while isinstance(node, sge.Not) or (isinstance(node, sge.Paren) and "written" not in node.meta):
        node = node.this
    kinds = ((sge.Between, "BETWEEN"), (sge.Like, "LIKE"), (_NULL_SAFE, "IS DISTINCT FROM"))
    return next((w for kind, w in kinds if isinstance(node, kind)), None)


def _unparenthesized(tree: Any) -> Any:
    """`tree` with what its parentheses hold in their place."""
    for paren in list(tree.find_all(sge.Paren)) if tree is not None else ():
        paren.replace(paren.this)
    return tree


def _check_tokens(query: str, tokens: Sequence[Any]) -> None:
    """Refuse a unary `+`, which SQLGlot drops, a number with an exponent, and a string
    with a backslash that SQLGlot reads otherwise than `_unescaped`, or that is not read."""
    _check_is(query, tokens)
    if any(t.token_type == TokenType.PLUS for t in tokens):
        with contextlib.suppress(SqlglotError):  # the lift's own parse says what is wrong
            _Parser(dialect=Snowflake()).parse(list(tokens), query)
    for t, after in itertools.zip_longest(tokens, tokens[1:]):
        kind = t.token_type.name
        # SQLGlot reads `TRUNC(d, 'MONTH')` and `DATE_TRUNC('MONTH', d)` as one function.
        if t.text.upper() in ("TRUNC", "TRUNCATE") and after is not None and after.text == "(":
            raise _refuse(
                f"{t.text.upper()} is not read in Snowflake SQL yet",
                "write DATE_TRUNC for a date or a timestamp",
                "TRUNC",
            )
        # Nor does its tree tell these from `WEEK` and `WEEKISO`.
        if t.text.upper() in ("WEEKOFYEAR", "WEEK_OF_YEAR") and after and after.text == "(":
            raise _refuse(
                f"{t.text.upper()} is not read in Snowflake SQL yet",
                "write WEEK, or WEEKISO for the ISO week",
                "WEEKOFYEAR",
            )
        if kind == "NUMBER" and "e" in t.text.lower():
            raise _refuse(
                f"the number {t.text} is not read in Snowflake SQL yet",
                "write it without an exponent",
                "LITERAL",
            )
        text = query[t.start : t.end + 1]
        if kind == "STRING" and "\\" in text and _unescaped(text) != t.text:
            raise _refuse(
                f"the string {text} is not read in Snowflake SQL yet, for one of its escapes",
                "write the character itself",
                "LITERAL",
            )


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


#: The functions the lift reads of texts only. `SUBSTR`'s positions are constants
#: (`_check_text_functions`), as is `LIKE`'s pattern.
_OF_TEXT = frozenset(
    {
        *("Trim", "Upper", "Lower", "Length", "Like", "Contains", "StartsWith", "EndsWith"),
        *("MD5", "SHA2"),
    }
)


def values(construct: str, operands: Sequence[Any], result: Any) -> bool:
    """The signatures the lift reads Snowflake's SQL at. `CAST` has its own
    (`_cast_reads`), `SUM` and arithmetic are read of numbers, and numbers are compared
    where their common type holds both (`_compares`)."""
    if construct in ("Column", "Is", "Not", "Paren"):
        return True  # `_column` says where a column of another type may stand
    if not all(map(reads, [*operands, result])):
        return False
    construct = construct.removesuffix(OVER)
    known = [t for t in operands if not t.is_null()]
    if construct == "Cast":
        return all(_cast_reads(t, result) for t in known)
    if construct == "Sum":
        return all(map(_number, operands))
    if construct in ("Greatest", "Least"):
        return bool(known) and (all(map(_number, known)) or all(t.is_date() for t in known))
    if construct in ("Add", "Sub", "Mul", "Div"):
        return len(known) == len(operands) and all(map(_number, known))
    if construct == "DateAdd":
        return bool(known) and known[0].is_date()
    if construct in _DATE_FUNCTIONS:
        return all(t.is_date() or t.is_timestamp() for t in known)
    if construct == "Round":
        return bool(known) and _number(known[0])
    if construct in ("Neg", "Abs"):
        return all(map(_number, known))
    if construct in ("NullSafeEQ", "NullSafeNEQ") and any(t.is_floating() for t in known):
        return False
    if construct == "DPipe":
        return all(t.is_string() or t.is_boolean() or _number(t) for t in known)
    if construct in _OF_TEXT:
        return all(t.is_string() for t in known)
    if construct == "Substring":
        return bool(known) and (known[0].is_string() or len(known) < len(operands))
    if construct in _COMPARED and known and all(map(_number, known)):
        return _compares(known)
    return True


_DATE_FUNCTIONS = frozenset(
    {
        "DateTrunc",
        "TimestampTrunc",
        "DateDiff",
        *(c.__name__ for c in (*PARTS, *WEEK_PARTS, *TIMESTAMP_PARTS)),
    }
)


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


def _is_date(text: str) -> bool:
    """Whether `text` is a date of the calendar, written `YYYY-MM-DD`."""
    if not _DATE.fullmatch(text):
        return False
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _length(t: Any) -> int | None:
    """The length a text type states, 1 for `CHAR` alone; None for any other type."""
    if not t.is_type(*sge.DataType.TEXT_TYPES) or _is_text(t):
        return None
    return int(t.expressions[0].name) if t.expressions else 1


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
            sql=_sql(node),
        )
    for e in texts:
        if not (e.constant and (e.value is None or _DATE.fullmatch(e.value))):
            raise _refuse(
                f"{_sql(node)} reads a text as a date, which Snowflake does in many formats",
                "write the date as 'YYYY-MM-DD'",
                "DATE",
                sql=_sql(node),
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


#: The arithmetic `_arithmetic` reads, by SQLGlot node class.
_ARITHMETIC: dict[type, str] = {sge.Add: "add", sge.Sub: "subtract", sge.Mul: "multiply"}


def _result_digits(name: str, a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int] | None:
    """Snowflake's type of `a + b`, `a - b` and `a * b` of numbers of the types `a` and
    `b`: the larger scale and one more integer digit, or the integer digits and the
    scales added, with at most 38 digits. None where Snowflake rounds: a product has at
    most 12 digits after the point (`PRODUCT_SCALE`), or a factor's own scale."""
    (p1, s1), (p2, s2) = a, b
    if name == "multiply":
        if s1 + s2 > max(PRODUCT_SCALE, s1, s2):
            return None
        p, s = p1 + p2, s1 + s2
    else:
        s = max(s1, s2)
        p = max(p1 - s1, p2 - s2) + s + 1
    return min(p, MAX_DIGITS), s


def _arithmetic(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """`+`, `-` and `*` of numbers, as decimals of Snowflake's type (`_result_digits`), a
    count or a row number widened to one. The plan raises past 38 digits, by the
    `overflow` option."""
    a, b = sub(node.this), sub(node.expression)
    name = _ARITHMETIC[type(node)]
    if any(e.type.is_null() or not _number(e.type) for e in (a, b)):
        raise _refuse(
            f"{_sql(node)}: {name} of {a.type} and {b.type} is not read in Snowflake SQL yet",
            "write a NUMBER on both sides, or compute it in Ibis",
            name.upper(),
            sql=_sql(node),
        )
    a, b = (e if e.type.is_decimal() else lf.to(e, _widened(e)) for e in (a, b))
    out = _result_digits(name, _digits(a.type), _digits(b.type))
    if out is None:
        raise _refuse(
            f"{_sql(node)} has more than {PRODUCT_SCALE} digits after the point, which "
            "Snowflake rounds, and is not read in Snowflake SQL yet",
            "cast a factor to fewer digits after the point, such as NUMBER(18, 6)",
            "MULTIPLY",
            sql=_sql(node),
        )
    t = dt.Decimal(*out, nullable=True)
    overflow = [{"name": "overflow", "preference": [lf.profile.overflow]}]
    return E(fn(name, [a.json, b.json], t, overflow), t)


def _if_then(cases: Sequence[tuple[Any, Any]], otherwise: Any) -> Any:
    """The plan's `CASE`."""
    return {"ifThen": {"ifs": [{"if": c, "then": v} for c, v in cases], "else": otherwise}}


def _divisor_depth(node: Any) -> int:
    """How many divisions lie one in the divisor of the next, from `node` outwards. The plan
    writes a divisor three times, so each level makes it three times as long."""
    depth = 1
    while (parent := node.parent) is not None:
        depth += isinstance(parent, sge.Div) and node is parent.expression
        node = parent
    return depth


def _divide(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """`a / b` of numbers: 6 more places than `a` has, rounded half away from zero. The plan
    divides `a · 10ᵏ` by `b · 10ᵏ`, a whole number, and raises where `b` is 0 or where
    `a · 10ᵏ` has more than 38 digits at the quotient's scale."""
    avg = node.meta.get(_AVG)
    shown = f"AVG({_sql(node.this.this)})" if avg else _sql(node)
    if _divisor_depth(node) > MAX_DIVISOR_DEPTH:
        raise _refuse(
            f"{shown} is in the divisor of a division {MAX_DIVISOR_DEPTH} times over, which is "
            "not read in Snowflake SQL yet",
            "compute the inner quotient in a model of its own",
            "DIVISION",
        )
    a, b = sub(node.this), sub(node.expression)
    if any(e.type.is_null() or not _number(e.type) for e in (a, b)):
        raise _refuse(
            f"{shown}: division of {a.type} by {b.type} is not read in Snowflake SQL yet",
            "write a NUMBER on both sides, or compute it in Ibis",
            "DIVISION",
        )
    a, b = (e if e.type.is_decimal() else lf.to(e, _widened(e)) for e in (a, b))
    (p1, s1), (p2, k) = _digits(a.type), _digits(b.type)
    if s1 > QUOTIENT_SCALE - 6:
        raise _refuse(
            f"{shown}: a number with more than {QUOTIENT_SCALE - 6} digits after the point is "
            "not divided in Snowflake SQL yet",
            "cast it to fewer digits after the point, such as NUMBER(18, 6)",
            "DIVISION",
        )
    if b.constant and not b.value:
        raise _refuse(
            f"{_sql(node)} divides by zero", "divide by another number", "DIVISION", sql=_sql(node)
        )
    overflow = [{"name": "overflow", "preference": [lf.profile.overflow]}]
    whole = b
    out = dt.Decimal(min(p1 + 6 + k, MAX_DIGITS), s1 + 6, nullable=True)
    num = lf.to(a, dt.Decimal(min(p1 + 6, MAX_DIGITS), s1 + 6, nullable=True))
    if k:
        shift = lf.to(E(literal(10**k, dt.int64), dt.int64, 10**k), dt.Decimal(k + 1, 0))
        num = E(fn("multiply", [num.json, shift.json], out, overflow), out)
        wide = dt.Decimal(min(p2 + k, MAX_DIGITS), k, nullable=True)
        whole = E(fn("multiply", [b.json, shift.json], wide, overflow), wide)
        whole = lf.to(whole, dt.Decimal(p2, 0, nullable=True), written=True)  # exact
    quotient = fn("sverify_decimal_div", [num.json, whole.json], out)
    if avg or b.constant or node.meta.get(_NOT_ZERO):
        return E(quotient, out)
    # The quotient by 0 is NULL in the plan: `b % b` raises there. It is NULL only where `b` is,
    # which the prover sees of `IS NULL`, as it doesn't see that `b % b` is 0 (#6873).
    raises = [{"name": "on_division_by_zero", "preference": ["ERROR"]}]
    rest = fn("modulus", [whole.json, whole.json], whole.type, raises)
    no_divisor = fn("is_null", [rest], dt.boolean)
    return E(_if_then([(no_divisor, literal(None, out))], quotient), out)


def _extremum(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """`GREATEST` and `LEAST`: NULL where a value is, which the shared lift's leave out."""
    if node.args.get("ignore_nulls"):
        name = f"{type(node).__name__.upper()}_IGNORE_NULLS"
        raise _refuse(f"{name} is not read in Snowflake SQL yet", "compute it in Ibis", name)
    es = {id(n): sub(n) for n in (node.this, *node.expressions)}
    if all(e.type.is_integer() or e.type.is_null() for e in es.values()):
        # Snowflake's whole numbers are NUMBERs, which the comparison is read for.
        es = {n: e if e.type.is_null() else lf.to(e, _widened(e)) for n, e in es.items()}
    best = SHARED[type(node)](lf, node, lambda n: es[id(n)], scope)
    nulls = [(fn("is_null", [e.json], dt.boolean), literal(None, best.type)) for e in es.values()]
    return E(_if_then(nulls, best.json), best.type)


def _widened(e: E) -> Any:
    """The decimal an integer is: a constant's of its own digits, a count's of 19."""
    if e.constant and e.value is not None:
        return dt.Decimal(len(str(abs(e.value))), 0, nullable=True)
    return dt.Decimal(*_digits(e.type), nullable=True)


def _date_add(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """`DATEADD(DAY, n, d)` of a date `d` and a constant whole number `n`: a date, as the
    shared lift reads `d + n`. `_check_date_add` refuses the other units."""
    d, n = sub(node.this), sub(node.expression)
    if not d.type.is_date():
        raise _refuse(
            f"{_sql(node)}: DATEADD of a {d.type} is not read in Snowflake SQL yet, of a DATE only",
            "cast a timestamp to DATE where its time doesn't matter, or compute it in Ibis",
            "DATEADD",
            sql=_sql(node),
        )
    if not (n.constant and n.type.is_integer() and n.value is not None):
        raise _refuse(
            f"{_sql(node)}: the number of days is read as a constant whole number only",
            "write a number, such as DATEADD(DAY, -1, d)",
            "DATEADD",
            sql=_sql(node),
        )
    plus = sge.Add(this=sge.null(), expression=sge.null())
    return SHARED[sge.Add](lf, plus, lambda e: d if e is plus.this else n, scope)


def _microseconds(node: Any, e: E) -> E:
    """`e`, refused if it is a timestamp of more than 6 digits, which the plan reads as a
    column that is passed on or compared with another one only (#2318)."""
    if e.type.is_timestamp() and (e.type.scale is None or e.type.scale > 6):
        raise _refuse(
            f"{_sql(node)}: a TIMESTAMP_NTZ without a precision has nanoseconds, and no "
            "function of one is read in Snowflake SQL yet",
            "store the column as a DATE or a TIMESTAMP_NTZ(6)",
            "TIMESTAMP_NTZ",
            sql=_sql(node),
        )
    return e


def _date_part(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """`YEAR(d)` and the other functions of `PARTS` and `TIMESTAMP_PARTS`."""
    a = _microseconds(node, sub(node.this))
    if a.type.is_date() and isinstance(node, TIMESTAMP_PARTS):
        raise _refuse(
            f"{_sql(node)} of a DATE is not read in Snowflake SQL yet, of a timestamp only",
            "cast the date to TIMESTAMP_NTZ(6)",
            node.sql_name(),
            sql=_sql(node),
        )
    if a.type.is_timestamp() and isinstance(node, WEEK_PARTS):
        raise _refuse(
            f"{_sql(node)} of a timestamp is not read in Snowflake SQL yet, of a DATE only",
            "cast the timestamp to DATE",
            node.sql_name(),
            sql=_sql(node),
        )
    return SHARED[type(node)](lf, node, lambda _: a, scope)


def _date_trunc(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """`DATE_TRUNC(unit, x)`: a timestamp of a timestamp, and a DATE of a date, where
    DuckDB's gives a timestamp (`E.midnight`)."""
    a = _microseconds(node, sub(node.this))
    unit = node.args["unit"].name.upper()
    if a.type.is_timestamp() and unit == "WEEK":
        raise _refuse(
            f"{_sql(node)}: DATE_TRUNC to a WEEK is read of a DATE only in Snowflake SQL so far",
            f"write DATE_TRUNC('{unit}', CAST(t AS DATE)), which gives a DATE",
            "DATE_TRUNC",
            sql=_sql(node),
        )
    if a.type.is_date() and unit not in ("MONTH", "WEEK"):
        raise _refuse(
            f"{_sql(node)}: DATE_TRUNC of a DATE is read to a MONTH or a WEEK only in Snowflake "
            "SQL so far",
            f"write DATE_TRUNC('{unit}', CAST(d AS TIMESTAMP_NTZ(6)))",
            "DATE_TRUNC",
            sql=_sql(node),
        )
    if a.type.is_timestamp() and a.type.scale < 6:  # exact, and the shared lift reads 6 digits
        a = lf.to(a, dt.Timestamp(scale=6, nullable=True), written=True)
    return dataclasses.replace(SHARED[type(node)](lf, node, lambda _: a, scope), midnight=False)


def _date_diff(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """`DATEDIFF(DAY, a, b)` of two dates. `_check_dates` refuses the other units."""
    es = {id(n): sub(n) for n in (node.this, node.expression)}
    for e in es.values():
        if not (e.type.is_date() or e.type.is_null()):
            raise _refuse(
                f"{_sql(node)}: DATEDIFF of a {e.type} is not read in Snowflake SQL yet, of "
                "two DATEs only",
                "cast both to DATE",
                "DATEDIFF",
                sql=_sql(node),
            )
    return SHARED[sge.DateDiff](lf, node, lambda n: es[id(n)], scope)


def _round(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """`ROUND(x)` and `ROUND(x, k)` of a number, for a constant `k` from 0 to `x`'s scale:
    the cast to `k` places, which rounds half away from zero too. The result has one digit
    more than `x`, so it holds what rounding up makes of 9.99."""
    a = sub(node.this)
    if a.type.is_null() or not _number(a.type):
        raise _refuse(
            f"{_sql(node)}: ROUND of a {a.type} is not read in Snowflake SQL yet, of a NUMBER only",
            "cast it to a NUMBER, or compute it in Ibis",
            "ROUND",
            sql=_sql(node),
        )
    k = sub(node.args["decimals"]) if node.args.get("decimals") is not None else None
    if k is not None and not (k.constant and k.type.is_integer() and k.value is not None):
        raise _refuse(
            f"{_sql(node)}: the number of places is read as a constant whole number only",
            "write a number, such as ROUND(x, 2)",
            "ROUND",
            sql=_sql(node),
        )
    places = 0 if k is None else k.value
    e = a if a.type.is_decimal() else lf.to(a, _widened(a))
    p, s = _digits(e.type)
    if places < 0:
        raise _refuse(
            f"{_sql(node)}: ROUND to tens or hundreds is not read in Snowflake SQL yet",
            "compute it in Ibis",
            "ROUND",
            sql=_sql(node),
        )
    if places > s:
        raise _refuse(
            f"{_sql(node)}: ROUND to {places} places of a number that has {s} is not read in "
            "Snowflake SQL yet",
            "leave ROUND out: it changes no value there",
            "ROUND",
            sql=_sql(node),
        )
    return lf.to(e, dt.Decimal(min(p + 1, MAX_DIGITS), places, nullable=True), written=True)


def _pipe(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """`a || b`, with a number or a boolean beside a text as `CAST(a AS VARCHAR)` gives it."""
    sub = read_once(sub)
    es = [sub(node.this), sub(node.expression)]
    if not any(e.type.is_string() for e in es):
        raise _refuse(
            f"{_sql(node)}: || without a text is not read in Snowflake SQL yet",
            "cast one side to VARCHAR",
            "||",
            sql=_sql(node),
        )

    def text(e: E) -> E:
        if e.type.is_string() or e.type.is_null():
            return e
        cast = sge.Cast(this=sge.null(), to=sge.DataType.build("VARCHAR"))
        return SHARED[sge.Cast](lf, cast, lambda _: e, scope)

    left, right = map(text, es)
    plain = sge.DPipe(this=sge.null(), expression=sge.null(), safe=True)
    return SHARED[sge.DPipe](lf, plain, lambda n: left if n.arg_key == "this" else right, scope)


def _trim(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """`TRIM`, `LTRIM` and `RTRIM`: of spaces only, or of the characters a constant lists."""
    if isinstance(node.args.get("position"), sge.Expression):  # SQLGlot's place for a third one
        raise _refuse(
            f"{_sql(node)}: TRIM takes at most two arguments",
            "leave it out",
            "TRIM",
            sql=_sql(node),
        )
    chars = node.args.get("expression")
    if chars is not None and not (isinstance(chars, sge.Literal) and chars.is_string):
        raise _refuse(
            f"{_sql(node)}: the characters to trim are read as a constant only",
            "write them as a text in quotes",
            "TRIM",
            sql=_sql(node),
        )
    return SHARED[sge.Trim](lf, node, sub, scope)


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
                sql=_sql(node),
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
            sql=_sql(node),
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
            sql=_sql(node),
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
    one, which the plan's type doesn't say: refused, but of NULL and of a constant that
    fits. A cast to a timestamp keeps every
    digit of the value, so it is the value itself, a date's its midnight, NULL's NULL."""
    sub = read_once(sub)
    a = sub(node.this)
    target = node.to
    if (length := _length(target)) is not None:
        x = node.this.unnest()
        fits = isinstance(x, sge.Literal) and x.is_string and len(x.name) <= length
        if fits or isinstance(x, sge.Null):
            return lf.to(a, dt.string, written=True)
        raise _refuse(
            f"{_sql(node)}: a text longer than the type raises in Snowflake, which is not read yet",
            "cast to VARCHAR without a length",
            "CAST",
            sql=_sql(node),
        )
    if target.is_type("timestampltz", "timestamptz"):
        raise _refuse(
            f"{_sql(node)}: a timestamp with a time zone is not read in Snowflake SQL yet",
            "cast to TIMESTAMP_NTZ",
            "CAST",
            sql=_sql(node),
        )
    if target.is_type("date"):
        _microseconds(node, a)
    if a.type.is_string() and target.is_type("date"):
        _check_date_text(node, [a, dataclasses.replace(a, type=dt.date)])
    if target.is_type("timestamp", "timestampntz"):
        wanted = int(target.expressions[0].name) if target.expressions else 9
        if a.type.is_null():
            return lf.to(a, dt.dtype(f"timestamp({wanted})"), written=True)
        if a.type.is_date():
            return lf.to(a, dt.Timestamp(scale=6, nullable=True), written=True)
        had = a.type.scale if a.type.is_timestamp() and a.type.scale is not None else 9
        if a.type.is_timestamp() and a.type.timezone is None and had <= wanted:
            return a
        raise _refuse(
            f"{_sql(node)} of a {a.type} is not read in Snowflake SQL yet",
            "read the column as a TIMESTAMP_NTZ, or cast it in Ibis",
            "CAST",
            sql=_sql(node),
        )
    return SHARED[sge.Cast](lf, node, sub, scope)


def _passes(node: Any, t: Any) -> bool:
    """Whether the column `node`, of type `t`, only passes through: an output, by its name or
    a `*`, of a SELECT that another one reads by name, or of the query if `t` is `carried`.
    A DISTINCT compares its outputs, and so may a set operation."""
    item = node.parent if isinstance(node.parent, sge.Alias) else node
    select = item.parent
    if not isinstance(select, sge.Select) or item.arg_key != "expressions":
        return False
    if select.args.get("distinct") or select.args.get("group"):
        return False
    around = select.parent
    if isinstance(around, sge.Subquery):
        around = around.parent
        return isinstance(around, sge.From | sge.Join)
    return t.carried if around is None else isinstance(around, sge.CTE | sge.Exists)


def _in_parentheses(node: Any) -> Any:
    """`node` with the parentheses around it."""
    while isinstance(node.parent, sge.Paren):
        node = node.parent
    return node


def _null_test(node: Any, e: E, t: Any, sub: Any) -> E | None:
    """The column `node`, of the `carried` type `t`, where only whether it is NULL is read:
    itself in `IS [NOT] NULL`, and in a `COUNT` 1 where it is not NULL; None elsewhere."""
    at = _in_parentheses(node)
    if not t.carried or node.table == CLOCK_TABLE:
        return None
    if isinstance(at.parent, sge.Is) and at.arg_key == "this":
        return e
    if isinstance(at.parent, sge.Count) and t.counted:
        present = sge.Not(this=sge.Is(this=node.copy(), expression=sge.Null()))
        return sub(sge.Case(ifs=[sge.If(this=present, true=sge.Literal.number(1))]))
    return None


def _column(lf: Any, node: Any, sub: Any, scope: Any) -> E:
    """A column. One of a type the front-end doesn't read keeps its place, and any use of
    its value is refused, but whether a `carried` one is NULL. So is the query's own output,
    but for a type of `CARRIED`."""
    e = SHARED[sge.Column](lf, node, sub, scope)
    if reads(e.type):
        return e
    t: Any = opaque(e.type)
    if _passes(node, t):
        return e
    if (test := _null_test(node, e, t, sub)) is not None:
        return test
    if node.table == CLOCK_TABLE:
        raise SqlUnsupported(
            "CURRENT_TIMESTAMP is not read here: its value is not read in Snowflake SQL yet, so "
            "only a query, a CTE or a subquery in FROM may give it as an output column",
            hint="pass the time in as a column or a constant",
            issue=ISSUE,
            construct="function current_timestamp",
            sql="CURRENT_TIMESTAMP",
        )
    # The shared lift gives the columns of a correlated subquery's condition names of its own.
    what = (
        "a column in the condition of a correlated subquery"
        if node.table in ("__inner", "__outer")
        else f"the column {node.name} of {node.table}"
    )
    if t.number or t.listed == "unknown":  # as an OpenLineage event gives such a number
        lacks = f"is a {t.listed}" if t.number else "is of an unknown type, or a NUMBER"
        raise _refuse(
            f"{what} {lacks} listed without its precision and scale",
            "write its type in full, in a dbt project's YAML for example as "
            "`data_type: number(12,2)`",
            "COLUMN",
        )
    if t.carried and isinstance(_in_parentheses(node).parent, sge.Count):  # a VARIANT
        raise _refuse(
            f"COUNT of {what}, a {t.listed}, is not read in Snowflake SQL yet: it leaves out a "
            "JSON null as well as a NULL",
            f"write COUNT(CASE WHEN {_sql(node)} IS NOT NULL THEN 1 END) to count a JSON null",
            "COLUMN",
        )
    raise _refuse(
        f"{what} is of type {t.listed}, which is not read in Snowflake SQL yet",
        "only give it as an output, or test it with IS NULL"
        if t.carried
        else "leave the column out",
        "COLUMN",
    )


def _check_clock(tree: sge.Expr) -> sge.Expr:
    """`NOW()` is no function of Snowflake's, though the shared lift reads it."""
    for node in tree.find_all(sge.Anonymous):
        if node.name.lower() == "now":
            raise _refuse(
                "Snowflake has no function NOW()", "write CURRENT_TIMESTAMP()", "function now"
            )
    return tree


TRANSLATIONS: Mapping[type, Any] = {
    **dict.fromkeys(_ARITHMETIC, _arithmetic),
    sge.Cast: _cast,
    sge.Coalesce: _coalesce,
    sge.Column: _column,
    sge.DateAdd: _date_add,
    sge.Div: _divide,
    **dict.fromkeys((sge.Greatest, sge.Least), _extremum),
    sge.DateDiff: _date_diff,
    sge.DateTrunc: _date_trunc,
    sge.TimestampTrunc: _date_trunc,
    **dict.fromkeys((*PARTS, *WEEK_PARTS, *TIMESTAMP_PARTS), _date_part),
    sge.DPipe: _pipe,
    sge.Literal: _literal,
    sge.Neg: _neg,
    sge.Paren: _paren,
    sge.Round: _round,
    sge.Trim: _trim,
    **dict.fromkeys((*_EQUALITY, *_NULL_SAFE, *_ORDER, sge.In, sge.Between), _compared),
}


@functools.cache
def snowflake_sql() -> Surface:
    """Snowflake's SQL as the lift reads it. A construct of `RULES` may read an option that
    Snowflake's table leaves open, as `UPPER` and `LOWER` read `case_mapping`. Its entry then
    states the type of the result and its value on NULL, and the checker's verdict under
    Snowflake's own profile (`Report.meaning`) names the option, with no basis, so that
    nothing is proved from the value there (ruling 641)."""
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
        context=CONTEXT_TYPES,
        checks=(_check_tokens,),
        rewrites=(
            _fold_names,
            _check_clock,
            _fold_aliases,
            _check_ctes,
            _bind_aliases,
            _check_text_functions,
            _check_coalesce,
            _check_date_add,
            _check_division,
            _check_avg,
            _check_dates,
            _check_round,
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
    upper = {
        folded: ibis.schema({c: opaque(t) for c, t in schemas[name].items()})
        for folded, name in names.items()
    }
    lifted = _spelled(lift(query, upper, semantics, surface=snowflake_sql()), _quoted(query))
    return dataclasses.replace(lifted, plan=_renamed(lifted.plan, names))
