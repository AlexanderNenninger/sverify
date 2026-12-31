"""DuckDB's SQL as sverify's lift reads it (#866): its `Surface`, with the
checks of the text SQLGlot's DuckDB dialect cannot tell apart, and the front
end `sverify_duckdb.PLUGIN` registers. The lift itself is shared
(`sverify.sql_lift`)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

import ibis.expr.datatypes as dt
import sqlglot as sg
import sqlglot.expressions as sge
from ibis.backends.sql.datatypes import DuckDBType

from sverify.sql_lift import (
    DUCKDB,
    RULES,
    E,
    Lifted,
    SqlUnsupported,
    Surface,
    lift,
    read_once,
    reading,
)
from sverify.sql_lift.surface import _KNOWN, CONTEXT_WORDS, context_column, full_name

#: Quoted text (strings, quoted names) and comments, which hold no numbers.
_QUOTED = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|--[^\n]*|/\*.*?\*/", re.S)
#: A number as written, from its first digit (not inside a name).
_NUMBER = re.compile(r"(?<![\w$.])\d[\w.]*")


def _check_numbers(query: str, tokens: Sequence[Any]) -> None:
    """Refuse a number with an underscore that is not between two digits
    (`1__2`, `1._5`). DuckDB reads such an underscore as the start of an
    alias (`1__2` is 1 named `__2`); SQLGlot reads every underscore as a digit
    separator (12), docs/upstream/bugs/SG-4.json."""
    for m in _NUMBER.finditer(_QUOTED.sub(" ", query)):
        if re.search(r"(?<!\d)_|_(?!\d)", m.group()):
            raise SqlUnsupported(
                f"the number {m.group()!r}: an underscore not between two digits is read "
                "differently by DuckDB and SQLGlot (SG-4)",
                hint="write the number without it",
                construct="NUMERIC LITERAL",
            )


def _check_date_bin(query: str, tokens: Sequence[Any]) -> None:
    """Refuse `date_bin(...)`: DuckDB 2.0.0 has no such function, but SQLGlot reads it as the
    node of `time_bucket`, so the tree cannot tell them apart."""
    from sqlglot.tokens import TokenType

    for tok, after in zip(tokens, tokens[1:], strict=False):
        if (
            tok.token_type == TokenType.VAR
            and tok.text.lower() == "date_bin"
            and after.token_type == TokenType.L_PAREN
        ):
            raise SqlUnsupported(
                "DuckDB has no function date_bin",
                hint="write time_bucket(width, ts[, origin])",
                construct="function date_bin",
            )


#: DuckDB's functions whose first argument is a unit, a string.
_UNIT_FUNCTIONS = frozenset(
    {"date_trunc", "datetrunc", "date_diff", "datediff", "date_sub", "datesub", "date_part",
     "datepart"}
)  # fmt: skip


def _check_date_units(query: str, tokens: Sequence[Any]) -> None:
    """Refuse a unit of `date_trunc`, `date_diff`, `date_sub` or `date_part`
    that is not a string: DuckDB reads `date_diff(t.unit, a, b)` as the unit
    in the column, and SQLGlot as the unit the column's name spells (`s`, a
    second), so the tree cannot tell them apart (#4351, L29, L30)."""
    from sqlglot.tokens import TokenType

    for tok, paren, unit in zip(tokens, tokens[1:], tokens[2:], strict=False):
        if (
            tok.text.lower() in _UNIT_FUNCTIONS
            and paren.token_type == TokenType.L_PAREN
            and unit.token_type != TokenType.STRING
        ):
            raise SqlUnsupported(
                f"{tok.text}'s unit must be a string constant, such as 'day'",
                hint="a unit read from a column is not supported",
                construct=f"function {tok.text.lower()}",
            )


def _check_intervals(query: str, tokens: Sequence[Any]) -> None:
    """Refuse `INTERVAL '… ago'`, which negates the interval in DuckDB.
    SQLGlot drops the `ago` of a single unit (`'1 day ago'` reads as
    `INTERVAL '1' DAY`), so the tree cannot tell (#626, docs/upstream/bugs/SG-8.json)."""
    from sqlglot.tokens import TokenType

    for before, tok in zip(tokens, tokens[1:], strict=False):
        if (
            before.token_type == TokenType.INTERVAL
            and tok.token_type == TokenType.STRING
            and re.search(r"\bago\b", tok.text, re.I)
        ):
            raise SqlUnsupported(
                f"INTERVAL {tok.text!r}: an interval with `ago` is not supported yet (SG-8)",
                hint="write a negative interval, INTERVAL '-1' DAY",
                construct="INTERVAL",
            )


def _builtin_schemas(tree: sge.Expr) -> sge.Expr:
    """A call qualified by its built-in schema (`main.lower(x)`,
    `system.main.lower(x)`) read as the bare function (#328). DuckDB reads
    no other qualifier of a built-in function (`pg_catalog.lower(x)` and
    `memory.main.lower(x)` are binder errors), so neither does the lift.
    SQLGlot reads `lower(x)` as `Lower` but the qualified call as an
    anonymous one, so the call is parsed again without its qualifier."""

    def bare(n: sge.Expr) -> sge.Expr:
        if isinstance(n, sge.Dot) and isinstance(n.expression, sge.Anonymous):
            path = [n.this] if not isinstance(n.this, sge.Dot) else [n.this.this, n.this.expression]
            names = [p.name.lower() if isinstance(p, sge.Identifier) else None for p in path]
            if names in (["main"], ["system", "main"]):
                return sg.parse_one(n.expression.sql("duckdb"), read="duckdb")
        return n

    return tree.transform(bare, copy=False)


def _between(lf: Any, node: sge.Between, sub: Any, scope: Any) -> E:
    """`x BETWEEN lo AND hi`. DuckDB's binder types `x` with `lo` first: two texts,
    or a text and a NULL, are VARCHAR, which it refuses to mix with a date or a
    time in `hi` (#5461). The shared rule reads the text as the date."""
    sub = read_once(sub)
    first = [sub(node.this).type, sub(node.args["low"]).type]
    if any(t.is_string() for t in first) and all(t.is_string() or t.is_null() for t in first):
        saved, lf.shared = lf.shared, None  # as the shared rule reads the upper bound
        try:
            high = sub(node.args["high"]).type
        finally:
            lf.shared = saved
        if high.is_temporal():
            raise SqlUnsupported(
                f"{node.sql(dialect='duckdb')} mixes text with a {high}, "
                "which DuckDB refuses in a BETWEEN",
                hint="cast the text to the type of the upper bound",
                construct="BETWEEN",
            )
    return RULES[sge.Between](lf, node, sub, scope)


#: What stands between two strings that DuckDB joins: blanks and `--` comments, with a line
#: break among them (duckdb-adjacent-strings).
_JOINS_STRINGS = re.compile(r"[ \t\f\v]*(--[^\r\n]*)?[\r\n]([ \t\f\v\r\n]|--[^\r\n]*[\r\n])*")

#: DuckDB's SQL as the lift reads it: its own semantics is `DUCKDB`, and its
#: generated lift table's semantics are `duckdb` and `duckdb-portable`.
DUCKDB_SQL = Surface(
    "duckdb",
    "DuckDB",
    DUCKDB,
    null_ordering="nulls_are_last",
    # An offset past the key's type widens the bound to the offset's
    # type (duckdb-range-offset-widens).
    range_offset_widens=True,
    full_key_of_all=True,
    types=DuckDBType,
    catalog="memory",
    db="main",
    generated={"duckdb": "duckdb", "portable": "duckdb-portable"},
    checks=(_check_numbers, _check_intervals, _check_date_bin, _check_date_units),
    rewrites=(_builtin_schemas,),
    translations={sge.Between: _between},
    joins_strings=_JOINS_STRINGS,
    known=_KNOWN,
    # One value per statement, the transaction's start
    # (duckdb-current-timestamp-per-statement).
    context={"now": dt.Timestamp(timezone="UTC", scale=6), "today": dt.date},
    # A string DuckDB cannot read is refused as DuckDB raises on it: no issue lifts it.
)


def lift_duckdb(query: str, schemas: Mapping[str, Any], semantics: str = "duckdb") -> Lifted:
    """DuckDB's SQL `query` lifted to a plan over the Ibis schemas `schemas`
    (by table name), under the profile `semantics` names (`"duckdb"` or
    `"portable"`): `sverify.sql_lift.lift` with DuckDB's surface."""
    return lift(query, schemas, semantics, surface=DUCKDB_SQL)


def read_tables(query: str) -> set[tuple[str, str, str]]:
    """The tables `query` reads, by DuckDB's resolution (`shop.main.orders`
    reads the input of that key); none where SQLGlot cannot parse it (the lift
    says why)."""
    with reading(DUCKDB_SQL):
        try:
            return {full_name(t) for t in sg.parse_one(query, read="duckdb").find_all(sge.Table)}
        except sg.errors.ParseError:
            return set()


def reads_context(query: str) -> Mapping[str, Any] | None:
    """The types of the context's columns where `query` reads
    `CURRENT_TIMESTAMP` or `CURRENT_DATE` (D80), else None; None also where
    SQLGlot cannot parse it (the lift says why). A query that names none of
    the functions is not parsed."""
    if not CONTEXT_WORDS.search(query):
        return None
    try:
        tree = sg.parse_one(query, read="duckdb")
    except sg.errors.ParseError:
        return None
    if any(context_column(n) for n in tree.walk()):
        return DUCKDB_SQL.context
    return None


def full_name_duckdb(table: sge.Table | str) -> tuple[str, str, str]:
    """A table name's (catalog, schema, name) as DuckDB resolves it."""
    with reading(DUCKDB_SQL):
        return full_name(table)
