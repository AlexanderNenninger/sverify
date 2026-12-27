"""`Store.where_refusal` for DuckDB: whether a source's `where` is a fact about
the row alone (#5740, ruling 565).

A source tests each change by itself, once, when it arrives. The text is one
DuckDB expression; every part of it must give the same answer for a row
whenever it is asked. A function is allowed only where DuckDB's catalogue says
its value is a function of its arguments: a name in no catalogue (the user's
own function), a volatile one, a macro that does not hold for the row, a window, an aggregate or a
subquery is refused. DuckDB also counts as stable within a query the functions
that read the clock or the connection, which are named here, and the calendar
functions of a zoned timestamp (`_ZONE`), which read the `TimeZone` setting;
the session pins that zone to UTC (#5677), so they are stable too.
A test holds both lists against DuckDB's catalogue.
"""

from __future__ import annotations

import functools
import json
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import duckdb
else:
    from sverify_duckdb.database import lazy as duckdb

_CLOCK = frozenset(
    [
        "current_database",
        "current_date",
        "current_localtime",
        "current_localtimestamp",
        "current_schema",
        "current_schemas",
        "current_setting",
        "get_current_time",
        "get_current_timestamp",
        "getvariable",
        "in_search_path",
        "now",
        "today",
        "transaction_timestamp",
        "txid_current",
    ]
)
_ZONE = frozenset(
    [
        "+",
        "-",
        "age",
        "century",
        "date_diff",
        "date_part",
        "date_sub",
        "date_trunc",
        "datediff",
        "datepart",
        "datesub",
        "datetrunc",
        "day",
        "dayname",
        "dayofmonth",
        "dayofweek",
        "dayofyear",
        "decade",
        "era",
        "generate_series",
        "hour",
        "isodow",
        "isoyear",
        "julian",
        "last_day",
        "make_timestamptz",
        "microsecond",
        "millennium",
        "millisecond",
        "minute",
        "month",
        "monthname",
        "quarter",
        "range",
        "second",
        "strftime",
        "time_bucket",
        "timezone",
        "timezone_hour",
        "timezone_minute",
        "week",
        "weekday",
        "weekofyear",
        "year",
        "yearweek",
    ]
)
_CLOCK_WORDS = frozenset(
    ["current_date", "current_time", "current_timestamp", "localtime", "localtimestamp"]
)
"""The spellings DuckDB reads as a keyword, which its parser gives as a column."""

_ONE_EXPRESSION = {
    "type": "SELECT_NODE",
    "where_clause": None,
    "group_expressions": [],
    "group_sets": [],
    "having": None,
    "qualify": None,
    "sample": None,
    "modifiers": [],
}
"""What `SELECT (<where>\\n)` is, parsed, when the text is one expression and nothing
more: a condition with a `LIMIT`, a `QUALIFY`, a sample or a second statement, or one
that closes the bracket and goes on, is another shape."""


@functools.cache
def _catalogue() -> dict[str, tuple[set[str | None], set[str]]]:
    """DuckDB's functions by name: the stabilities and the kinds of their overloads.
    A macro has no stability."""
    con = duckdb.connect()
    try:
        rows = con.sql(
            "SELECT function_name, stability, function_type FROM duckdb_functions()"
        ).fetchall()
    finally:
        con.close()
    out: dict[str, tuple[set[str | None], set[str]]] = {}
    for name, stability, kind in rows:
        stabilities, kinds = out.setdefault(name.lower(), (set(), set()))
        stabilities.add(stability)
        kinds.add(kind)
    return out


@functools.cache
def _macros() -> dict[str, list[tuple[frozenset[str], str]]]:
    """DuckDB's macros by name: the parameters and the definition of each overload."""
    con = duckdb.connect()
    try:
        rows = con.sql(
            "SELECT function_name, parameters, macro_definition FROM duckdb_functions() "
            "WHERE function_type = 'macro'"
        ).fetchall()
    finally:
        con.close()
    out: dict[str, list[tuple[frozenset[str], str]]] = {}
    for name, parameters, definition in rows:
        out.setdefault(name.lower(), []).append((frozenset(parameters), definition))
    return out


@functools.cache
def _macro_words() -> frozenset[str]:
    """The macros that take no argument, which DuckDB reads as a column name
    (`current_user`)."""
    return frozenset(n for n, overloads in _macros().items() if any(not p for p, _ in overloads))


def _walk(x: Any, found: list[tuple[str, str]]) -> None:
    if isinstance(x, dict):
        match x.get("class"):
            case "FUNCTION":
                name = str(x["function_name"]).lower()
                if name == "age" and len(x["arguments"]) != 2:
                    # One argument, or none in `ts.age()`, is subtracted from the
                    # current date; the catalogue lists age(TIMESTAMP) as CONSISTENT.
                    found.append(("clock", "age without a second argument, the clock"))
                found.append(("function", name))
            case "WINDOW":
                found.append(("window", "a window function"))
            case "SUBQUERY":
                found.append(("query", "a query"))
            case "COLUMN_REF":
                found.append(("column", str(x["column_names"][-1]).lower()))
        for v in x.values():
            _walk(v, found)
    elif isinstance(x, list):
        for v in x:
            _walk(v, found)


def _parse(expression: str) -> tuple[list[tuple[str, str]] | None, str]:
    """What `expression` reads, if it is one expression and nothing more, else why not."""
    con = duckdb.connect()
    try:
        # The line break lets a trailing `--` comment end before the bracket.
        text = f"SELECT ({expression}\n)"
        tree = json.loads(con.sql("SELECT json_serialize_sql(?)", params=[text]).fetchall()[0][0])
    except duckdb.Error as e:
        return None, f"cannot be read: {e}"
    finally:
        con.close()
    if tree.get("error"):
        return None, f"is not one expression: {tree['error_message']}"
    statements = tree["statements"]
    node = statements[0]["node"] if len(statements) == 1 else {}
    if (
        any(node.get(k) != v for k, v in _ONE_EXPRESSION.items())
        or node["from_table"]["type"] != "EMPTY"
        or len(node["select_list"]) != 1
    ):
        return None, "is not one expression: it has text after the condition"
    found: list[tuple[str, str]] = []
    _walk(node["select_list"][0], found)
    return found, ""


def _refusal(
    found: list[tuple[str, str]], parameters: frozenset[str], called: tuple[str, ...]
) -> str | None:
    """Why what an expression reads is not a fact about the row. `parameters` are the
    names of a macro's own arguments, which are no column; `called` are the macros
    being read, so that a macro that calls itself is refused."""
    catalogue = _catalogue()
    for kind, name in found:
        if kind == "column" and (name in parameters or name not in _CLOCK_WORDS | _macro_words()):
            continue
        if kind not in ("function", "column"):
            return f"reads {name}, which is not a fact about the row"
        stabilities, kinds = catalogue.get(name, (set(), set()))
        if name in _CLOCK or name in _CLOCK_WORDS:
            return f"reads {name}, the clock or the connection"
        if not kinds:
            return f"calls {name}, which DuckDB does not list as a function"
        if "VOLATILE" in stabilities:
            return f"calls {name}, which is not a function of the row"
        if "macro" in kinds and (why := _macro_refusal(name, called)):
            return why
        if not kinds & {"scalar", "macro"}:
            return f"calls {name}, which reads other rows"
    return None


def _macro_refusal(name: str, called: tuple[str, ...]) -> str | None:
    """Why the DuckDB macro `name` is not a function of its arguments: the same rule,
    applied to the definition of each overload and to the macros it calls."""
    if name in called:
        return f"calls {name}, a macro that calls itself"
    for parameters, definition in _macros()[name]:
        found, why = _parse(definition)
        if found is None:
            return f"calls {name}, a macro that {why}"
        if reason := _refusal(found, parameters, (*called, name)):
            return f"calls {name}, a macro that {reason}"
    return None


def where_refusal(where: str) -> str | None:
    """`Store.where_refusal`: None where `where` is one expression every part of
    which depends on the row alone, else the reason. Fails closed: a name DuckDB
    does not list is refused too."""
    found, why = _parse(where)
    return why if found is None else _refusal(found, frozenset(), ())
