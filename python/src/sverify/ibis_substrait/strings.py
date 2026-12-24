"""String rules of the Ibis producer, with LIKE, regular expressions and digests.

Part of the Ibis producer (`sverify.ibis_substrait`), derived from
ibis-substrait (Apache License 2.0); `__init__.py` notes the changes.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import ibis.expr.datatypes as dt
import ibis.expr.operations as ops

from sverify._plan_read import class_edge_dashes
from sverify.ibis_substrait._base import (
    CONSTANT_FIX,
    Exprs,
    register,
    register_refusals,
    table_rules,
)
from sverify.plan_json import (
    Json,
    ProducerUnsupported,
    Unsupported,
    call,
    chain,
    if_then,
    literal,
    substring_left,
)

_URL_PARTS = ("Authority", "File", "Fragment", "Host", "Path", "Protocol", "Query", "UserInfo")


def _string_contains(x: Exprs, op: Any) -> Json:
    return call("gt", [call("strpos", [x(op.haystack), x(op.needle)]), literal(0, dt.int64)])


def _like(name: str) -> Callable[[Exprs, Any], Json]:
    def rule(x: Exprs, op: Any) -> Json:
        if op.escape is not None:
            raise ProducerUnsupported(
                f"{name.upper()} with an escape character is not supported",
                construct=f"function {name}",
            )
        return call(name, [x(op.arg), x(op.pattern)])

    return rule


def _trim(name: str) -> Callable[[Exprs, Any], Json]:
    whitespace = " \t\n\r\x0b\x0c"
    return lambda x, op: call(name, [x(op.arg), literal(whitespace, dt.string)])


def _substring(x: Exprs, op: Any) -> Json:
    # Ibis counts from 0, and from the end for negative starts.
    if isinstance(op.length, ops.Literal) and op.length.value < 0:
        raise ProducerUnsupported("substring with a negative length", construct="function substr")
    if op.length is not None and op.length.find(ops.Field):
        raise Unsupported(
            "substring with a length that comes from a column is not supported: "
            "use a constant length, or write the cases you need with ifelse",
            construct="function substr",
        )
    # Ibis's DuckDB SQL: a start still below 1 after adding the length counts
    # from the end again, as DuckDB's `substring` does (`WRAP_FROM_END`, the
    # option omitted): `substr(-10, 3)` of 'hello' is 'ell' (#4352, M31).
    start = call("add", [x(op.start, dt.int64), literal(1, dt.int64)])
    start = if_then(
        [(call("gte", [start, literal(1, dt.int64)]), start)],
        call("add", [start, call("character_length", [x(op.arg)])]),
    )
    args = [x(op.arg), start] + ([] if op.length is None else [x(op.length, dt.int64)])
    return call("substring", args)


def _given(bound: Any) -> bool:
    """Whether a slice bound is given: not omitted, and not a NULL constant."""
    return bound is not None and not (isinstance(bound, ops.Literal) and bound.value is None)


def _string_slice(x: Exprs, op: Any) -> Json:
    # Ibis's rewrite: `end - start` characters from `start` (0 if omitted).
    # Its DuckDB SQL, `array_slice(s, ifnull(start + 1, 1), ifnull(end, -1))`,
    # takes a NULL bound as omitted (#4352, M32, M49): so does a NULL constant
    # here, and a bound from a column, which may be NULL, is refused.
    if op.start is not None and op.start.find(ops.Field):
        raise ProducerUnsupported(
            "a string slice whose start comes from a column (Ibis's DuckDB SQL reads a "
            "NULL start as 0); use a constant start, or s.substr(start)",
            construct="function substr",
        )
    start = op.start if _given(op.start) else ops.Literal(0, dt.int64)
    if not _given(op.end):
        length = None
    elif isinstance(start, ops.Literal) and isinstance(op.end, ops.Literal):
        length = ops.Literal(op.end.value - start.value, dt.int64)
    else:
        length = ops.Subtract(op.end, start)
    return _substring(x, ops.Substring(op.arg, start=start, length=length))


def _capitalize(x: Exprs, op: Any) -> Json:
    # Ibis's rewrite: the first character in upper case, the rest in lower case.
    arg, one = x(op.arg), literal(1, dt.int64)
    first = call("upper", [call("substring", [arg, one, one])])
    rest = call("lower", [call("substring", [arg, literal(2, dt.int64)])])
    return call("str_concat", [first, rest])


def _pad(left: bool) -> Callable[[Exprs, Any], Json]:
    def rule(x: Exprs, op: Any) -> Json:
        # `s` if it has `length` characters or more, otherwise `pad` repeated
        # `length - length(s)` times on that side (a longer `pad` is not cut
        # to `length`).
        arg, n = x(op.arg), x(op.length, dt.int64)
        size = call("character_length", [arg])
        fill = call("repeat", [x(op.pad), call("subtract", [n, size])])
        padded = call("str_concat", [fill, arg] if left else [arg, fill])
        return if_then([(call("lte", [n, size]), arg)], padded)

    return rule


def _str_right(x: Exprs, op: Any) -> Json:
    # The last `n` characters, or all but the first `-n` for a negative `n`.
    arg, n, one = x(op.arg), x(op.nchars, dt.int64), literal(1, dt.int64)
    last = call("add", [call("subtract", [call("character_length", [arg]), n]), one])
    start = if_then([(call("lt", [n, literal(0, dt.int64)]), call("subtract", [one, n]))], last)
    return substring_left([arg, start])


def _replace(x: Exprs, op: Any) -> Json:
    if not isinstance(op.pattern, ops.Literal) or not isinstance(op.replacement, ops.Literal):
        raise Unsupported(
            "replace needs a constant pattern and replacement", construct="function replace"
        )
    return call("replace", [x(op.arg), x(op.pattern), x(op.replacement)])


def _string_join(x: Exprs, op: Any) -> Json:
    # `concat_ws(sep, …)`: the arguments that are not NULL, joined by `sep`
    # ('' if all are NULL, NULL if `sep` is). Each is `sep || a`, or '' for a
    # NULL `a`; the first `sep` is dropped.
    sep, empty = x(op.sep), literal("", dt.string)
    parts = [call("coalesce", [call("str_concat", [sep, x(a)]), empty]) for a in op.arg]
    start = call("add", [call("character_length", [sep]), literal(1, dt.int64)])
    return call("substring", [chain("str_concat", parts), start])


def _find_in_set(x: Exprs, op: Any) -> Json:
    # Ibis's DuckDB SQL: `CASE WHEN needle IS NULL THEN NULL ELSE
    # COALESCE(LIST_INDEXOF(values, needle), 0) END - 1`: the first equal
    # value's index, -1 if absent, NULL for a NULL needle (#2688).
    needle = x(op.needle)
    ifs = [(call("is_null", [needle]), literal(None, dt.int64))]
    ifs += [(call("equal", [needle, x(v)]), literal(k, dt.int64)) for k, v in enumerate(op.values)]
    return if_then(ifs, literal(-1, dt.int64))


def _translate(x: Exprs, op: Any) -> Json:
    raise Unsupported(
        "translate is not modelled yet (#60): the portable semantics has no character "
        "mapping; chain .replace() for each character",
        construct="function translate",
    )


def _string_concat(x: Exprs, op: Any) -> Json:
    # NULL if any argument is: `str_concat` propagates NULLs.
    return chain("str_concat", [x(a) for a in op.arg])


def _pattern(op: Any) -> Json:
    """The constant pattern of a regular expression, as the SQL lift sends it."""
    p = op.pattern.value
    return literal(None if p is None else class_edge_dashes(p), dt.string)


def _regex_search(x: Exprs, op: Any) -> Json:
    if not isinstance(op.pattern, ops.Literal):
        raise ProducerUnsupported(
            "regular expressions must be constants",
            CONSTANT_FIX,
            construct="REGEXP",
        )
    arg = x(op.arg)
    matches = call("array_length", [call("regexp_match", [arg, _pattern(op)])])
    found = call(
        "coalesce", [call("gt", [matches, literal(0, dt.int64)]), literal(False, dt.boolean)]
    )
    return if_then([(call("is_null", [arg]), literal(None, dt.boolean))], found)


def _regex_extract(x: Exprs, op: Any) -> Json:
    if not isinstance(op.pattern, ops.Literal) or not isinstance(op.index, ops.Literal):
        raise ProducerUnsupported(
            "re_extract needs a constant pattern and group",
            CONSTANT_FIX,
            construct="function re_extract",
        )
    return call("regexp_extract", [x(op.arg), _pattern(op), x(op.index, dt.int64)])


def _regex_replace(x: Exprs, op: Any) -> Json:
    if not isinstance(op.pattern, ops.Literal) or not isinstance(op.replacement, ops.Literal):
        raise ProducerUnsupported(
            "re_replace needs a constant pattern and replacement",
            CONSTANT_FIX,
            construct="function re_replace",
        )
    # Every match, as Ibis's SQL does (DuckDB's flag `'g'`).
    args = [x(op.arg), _pattern(op), x(op.replacement), literal("g", dt.string)]
    return call("regexp_replace", args)


def _string_split(x: Exprs, op: Any) -> Json:
    # DuckDB's own function, a black box to the model, as in SQL.
    return call("string_split", [x(op.arg), x(op.delimiter)])


def _hex_digest(x: Exprs, op: Any) -> Json:
    if op.how not in ("md5", "sha256") or not op.arg.dtype.is_string():
        raise ProducerUnsupported(
            f"hexdigest({op.how!r}) of {op.arg.dtype} is not supported; "
            "md5 and sha256 of strings are",
            construct="function hexdigest",
        )
    return call(op.how, [x(op.arg)])


def _string_find(x: Exprs, op: Any) -> Json:
    # Ibis counts from 0 (-1 when absent): one less than `strpos`.
    if op.end is not None:
        raise ProducerUnsupported("find with an end is not supported", construct="function find")
    arg, sub, one = x(op.arg), x(op.substr), literal(1, dt.int64)
    if op.start is None:
        return call("subtract", [call("strpos", [arg, sub]), one])
    # Ibis on DuckDB and the reference differ only at a negative start, which no
    # decision gives a meaning: a start is a non-negative integer literal (D74,
    # ruling 425).
    value = op.start.value if isinstance(op.start, ops.Literal) else None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ProducerUnsupported(
            "find from a start other than a non-negative integer literal is not supported; "
            "give the start as a literal, or slice the string before the find",
            construct="function find",
        )
    # From `start`: `COALESCE(NULLIF(strpos(substring(s, start + 1), t) + start,
    # start), 0) - 1`, -1 when absent.
    start = x(op.start, dt.int64)
    rest = substring_left([arg, call("add", [start, one])])
    pos = call("add", [call("strpos", [rest, sub]), start])
    found = call("coalesce", [call("nullif", [pos, start]), literal(0, dt.int64)])
    return call("subtract", [found, one])


register(
    {
        # The function table's: `upper`, `lower`, `starts_with`, `repeat`, …
        **table_rules("strings"),
        ops.StringContains: _string_contains,
        ops.StringSQLLike: _like("like"),
        ops.StringSQLILike: _like("ilike"),
        ops.Strip: _trim("btrim"),
        ops.LStrip: _trim("ltrim"),
        ops.RStrip: _trim("rtrim"),
        ops.Substring: _substring,
        ops.StringSlice: _string_slice,
        ops.Capitalize: _capitalize,
        ops.LPad: _pad(left=True),
        ops.RPad: _pad(left=False),
        ops.StrRight: _str_right,
        ops.StringReplace: _replace,
        ops.StringJoin: _string_join,
        ops.FindInSet: _find_in_set,
        ops.Translate: _translate,
        ops.StringConcat: _string_concat,
        ops.RegexSearch: _regex_search,
        ops.RegexExtract: _regex_extract,
        ops.RegexReplace: _regex_replace,
        ops.HexDigest: _hex_digest,
        ops.StringFind: _string_find,
        ops.StringSplit: _string_split,
    }
)


register_refusals(
    {
        "Hash": "hash() is the engine's own and changes between versions; use hexdigest('md5') "
        "or hexdigest('sha256')",
        # Ibis's URL parts: `host()`, `protocol()`, …
        **dict.fromkeys(
            [f"Extract{p}" for p in _URL_PARTS],
            "URL parts are not modelled; extract them with re_extract",
        ),
    }
)
