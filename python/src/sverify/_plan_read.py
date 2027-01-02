"""Reading Lean's written plans: the protobuf JSON that `substrait-check`
writes, decoded once for every backend that reads it (the SQL writer,
`sverify.sql.core`, and the Polars engine).

Internal: not part of sverify's public API. `sverify.plan_json` is the other
direction, the producers' encoding.

The decoders return neutral values (a kind and a payload); each backend maps
them to its own types. Every decoder raises `err`, the caller's
`Unsupported`, on what it does not read.
"""

from __future__ import annotations

import base64
import json
import math
import re
from collections.abc import Collection, Mapping, Sequence
from fractions import Fraction
from typing import Any

#: `Text.substrMax`: `substring`'s offsets lie in `[-SUBSTR_MAX, SUBSTR_MAX)`,
#: its lengths below `SUBSTR_MAX` (#336).
SUBSTR_MAX = 2**32
#: `Text.repeatMax`: the longest string `repeat` writes, in bytes; past it the
#: reference raises. It lies below every engine's own limit on a string (DuckDB
#: raises past 2^32 - 1 bytes, `duckdb-exec-size-limits`; Polars panics past
#: u32::MAX, `polars-exec-size-limits`; Spark holds a string in one JVM byte
#: array, `spark-exec-size-limits`), so the writers' guard raises before an
#: engine fails on its own (ruling 267).
REPEAT_MAX = 2**31 - 1
US_PER_DAY = 86_400_000_000
#: The reference's dates, 0001-01-01 to 9999-12-31 (`Time.dayMin`,
#: `Time.dayMax`, #251), and its timestamps, their midnight to the last
#: microsecond of 9999-12-31 (`Time.tsMin`, `Time.tsMax`, D32): days and
#: microseconds since 1970-01-01.
DAY_MIN, DAY_MAX = -719162, 2932896
TS_MIN, TS_MAX = -62135596800000000, 253402300799999999
#: The counts a computed timestamp may take, ±(2⁶³ − 2) µs (`tsCountMin`, D82).
TS_COUNT_MIN, TS_COUNT_MAX = -(2**63) + 2, 2**63 - 2

Err = type[Exception]

_INTS = ("i8", "i16", "i32", "i64")


def objects(plan: object, ordered: bool = False) -> list[dict[str, Any]]:
    """The JSON objects of `plan` (protobuf JSON, parsed): with `ordered`, in
    document order (an object before what it holds, siblings in turn), else in
    the walk's own order. The walk keeps its own stack, so a plan of any depth
    is read (#2760, #2769), and is a plain loop, a list rather than a
    generator: per object a generator's resume costs more than the walk
    (#2855), and keeping document order costs a `reversed` per container, paid
    only by the walks whose result depends on it."""
    out: list[dict[str, Any]] = []
    todo = [plan]
    if not ordered:
        # Every value goes on the stack, and a scalar is dropped as it comes off:
        # one `extend` per container is cheaper than a test per value.
        while todo:
            node = todo.pop()
            if type(node) is dict:
                out.append(node)
                todo.extend(node.values())
            elif type(node) is list:
                todo.extend(node)
        return out
    while todo:
        node = todo.pop()
        if type(node) is dict:
            out.append(node)
            node = node.values()
        elif type(node) is not list:
            continue  # a scalar plan
        # Only containers go on the stack, last first, so they come off in order.
        for v in reversed(node):
            if type(v) is dict or type(v) is list:
                todo.append(v)
    return out


def rel_at(node: dict, path: Sequence[Any]) -> dict | None:
    """The relation at `path` below `node`: steps `input`, `left`, `right`, or
    `inputs` with an index (`Rel.jsonPath`, as the checker gives an as-of
    join's place); None where the plan has no such relation."""
    steps = iter(path)
    for step in steps:
        body = next(iter(node.values()), None) if len(node) == 1 else None
        if not isinstance(body, dict):
            return None
        child = body.get(step)
        if step == "inputs":
            i = next(steps, None)
            child = child[i] if isinstance(child, list) and isinstance(i, int) else None
        if not isinstance(child, dict):
            return None
        node = child
    return node


def union_inputs(r: Mapping[str, Any]) -> list[Any]:
    """The inputs of the SetRel `r`, with a first input that is itself a
    `UNION ALL` (no `RelCommon`) under a `UNION ALL` replaced by its own
    inputs, down the chain (#2769). Lean folds a SetRel's inputs from the
    left, so the list is the leaves of the same fold, in order: a left-deep
    chain, as Ibis and the checker write a wide union, is read flat, and a
    writer that recurses per relation does not recurse per column. Any other
    operator, or an input past the first, keeps its own node."""
    xs = r.get("inputs") or []
    if r.get("op") != "SET_OP_UNION_ALL":
        return list(xs)
    tails: list[list[Any]] = []
    while xs:
        first = xs[0]
        inner = first.get("set") if isinstance(first, dict) and len(first) == 1 else None
        if (
            not isinstance(inner, dict)
            or inner.get("op") != "SET_OP_UNION_ALL"
            or inner.get("common")
            or not isinstance(inner.get("inputs"), list)
            or not inner["inputs"]
        ):
            break
        tails.append(xs[1:])
        xs = inner["inputs"]
    return [*xs, *(x for tail in reversed(tails) for x in tail)]


def quantile_fraction(
    q: str | Fraction, engine: str, err: Err = ValueError, digits: int = 18
) -> tuple[int, int]:
    """A quantile's fraction `q`, a decimal read exactly, as `(numerator,
    denominator)` in lowest terms, for an engine that finds the quantile's
    neighbours by integer arithmetic on `n·numerator` (Spark's `DECIMAL(38)`,
    Polars's `Int128`). Past `digits` decimals that product may leave them:
    refused with `err`."""
    f = Fraction(q)
    if f.denominator > 10**digits:
        raise err(
            f"quantile fraction {q}: {engine}'s quantile takes at most {digits} decimals; "
            f"write the fraction with at most {digits} decimals"
        )
    return f.numerator, f.denominator


def short(j: Any) -> str:
    s = json.dumps(j, separators=(",", ":"))
    return s if len(s) <= 80 else s[:80] + "…"


def integer(j: Any, err: Err = ValueError) -> int:
    """An integer, as a JSON number or a string of digits (64-bit values)."""
    if isinstance(j, int) and not isinstance(j, bool):
        return j
    if isinstance(j, str) and re.fullmatch(r"-?\d+", j):
        return int(j)
    raise err(f"expected integer, got {j!r}")


def natural(j: dict, k: str, err: Err = ValueError) -> int:
    """The non-negative integer member `k`, 0 if absent."""
    v = j.get(k) if isinstance(j, dict) else None
    i = 0 if v is None else integer(v, err)
    if i < 0:
        raise err(f"expected non-negative integer, got {i}")
    return i


def base_name(name: str) -> str:
    """A function's name without its signature (`add:i64_i64` → `add`)."""
    return name.split(":")[0]


def function_names(plan: Any, err: Err = ValueError) -> dict[int, str]:
    """The plan's function anchors and their full names; the first
    declaration of an anchor wins."""
    fns: dict[int, str] = {}
    exts = plan.get("extensions") if isinstance(plan, dict) else None
    if exts is None:
        return fns
    if not isinstance(exts, list):
        raise err("expected an array in 'extensions'")
    for e in exts:
        f = e.get("extensionFunction") if isinstance(e, dict) else None
        if f is None:
            continue
        name = f.get("name") if isinstance(f, dict) else None
        if name is None:
            raise err(f"missing field 'name' in {short(f)}")
        fns.setdefault(natural(f, "functionAnchor", err), name)
    return fns


# --- Types ------------------------------------------------------------------


#: The types sverify carries and never reads: the list of `opaqueTypes` in
#: `frontend/Sverify/Frontend/Parse.lean`. Lean's `typeKind` also makes a
#: timestamp or time opaque at a precision other than 6; this list leaves that
#: rule out, and the Ibis producer writes precision 6 only.
OPAQUE_TYPES = ("binary", "fixedBinary", "map", "uuid", "userDefined")


def holds_opaque(t: Any) -> bool:
    """Does the Substrait type `t` hold an opaque type anywhere? A list or
    struct that holds one is opaque as a whole."""
    return _holds(t, OPAQUE_TYPES)


def holds_struct(t: Any) -> bool:
    """Is the Substrait type `t` a struct, also one without fields, or does a list or map
    in it hold one?"""
    return _holds(t, ("struct",))


def _holds(t: Any, kinds: Collection[str]) -> bool:
    if isinstance(t, dict):
        return any(k in kinds or _holds(v, kinds) for k, v in t.items())
    if isinstance(t, list):
        return any(_holds(x, kinds) for x in t)
    return False


def nested_names(t: Any) -> int:
    """How many names the Substrait type `t` adds to a `NamedStruct`'s
    `names` after its own: the fields of a struct (and theirs), and those of
    a struct inside a list or map, depth first."""
    if not isinstance(t, dict) or len(t) != 1:
        return 0
    ((kind, body),) = t.items()
    if kind == "struct":
        return sum(1 + nested_names(c) for c in body.get("types", []))
    if kind == "list":
        return nested_names(body.get("type"))
    if kind == "map":
        return nested_names(body.get("key")) + nested_names(body.get("value"))
    return 0


def column_names(schema: Mapping[str, Any]) -> list[str]:
    """The top-level column names of a `NamedStruct` (a read's `baseSchema`),
    without the names of struct fields below them. A schema without types
    names columns only."""
    names = list(schema.get("names") or [])
    types = (schema.get("struct") or {}).get("types")
    if types is None:
        return names
    out, i = [], 0
    for t in types:
        if i >= len(names):
            break
        out.append(names[i])
        i += 1 + nested_names(t)
    return out


def type_kind(t: Any) -> tuple[str, Any] | None:
    """A Substrait type as a kind and its payload, `None` for one Lean does
    not write:

    `int` (its key), `float` (its key), `str`, `bool`, `date`, `interval`,
    `time`, `instant` and `tod` (their precision, `None` if malformed), `decimal`
    (precision and scale), `list` (the element type), `struct` (the field
    types) and `opaque` (an opaque column's type, D67: carried, never read)."""
    if not isinstance(t, dict):
        return None
    if holds_opaque(t):
        return "opaque", t
    if key := next((k for k in _INTS if k in t), None):
        return "int", key
    if key := next((k for k in ("fp32", "fp64") if k in t), None):
        return "float", key
    if "timestamp" in t:
        return "time", 6
    if "precisionTimestamp" in t:
        return "time", _precision(t["precisionTimestamp"])
    # An instant: a UTC-zoned timestamp (`Kind.timeTz`, #1725).
    if "precisionTimestampTz" in t:
        return "instant", _precision(t["precisionTimestampTz"])
    if "date" in t:
        return "date", None
    if "time" in t:
        return "tod", 6
    if "precisionTime" in t:
        return "tod", _precision(t["precisionTime"])
    if any(k in t for k in ("string", "varchar", "fixedChar")):
        return "str", None
    if "bool" in t:
        return "bool", None
    if "intervalDayToSecond" in t:
        return "interval", None
    # A scale of 0 is left out of the JSON (`typeKind`).
    if isinstance(d := t.get("decimal"), dict):
        return "decimal", (d.get("precision", 38), d.get("scale", 0))
    if isinstance(lt := t.get("list"), dict):
        return "list", lt.get("type")
    if isinstance(st := t.get("struct"), dict):
        return "struct", st.get("types", [])
    return None


def _precision(body: Any) -> int | None:
    return body.get("precision", 0) if isinstance(body, dict) else None


# --- Literals ---------------------------------------------------------------

_LITERAL_KEYS = (
    "boolean", *_INTS, "fp32", "fp64", "string", "null", "decimal",
    "precisionTimestamp", "precisionTimestampTz", "timestamp", "date", "precisionTime", "time",
    "intervalDayToSecond", "intervalYearToMonth", "intervalCompound", "list", "struct", "emptyList",
)  # fmt: skip


def parse_double(s: str) -> float | None:
    """A double written as a string: `NaN`, `Infinity` and `-Infinity` as
    Lean writes them (case and a `+` aside), or a JSON number."""
    t = s.strip().lower()
    if t in ("inf", "+inf", "infinity", "+infinity"):
        return math.inf
    if t in ("-inf", "-infinity"):
        return -math.inf
    if t == "nan":
        return math.nan
    try:
        n = json.loads(t)
    except ValueError:
        return None
    return float(n) if isinstance(n, int | float) and not isinstance(n, bool) else None


def literal(lit: Any, err: Err = ValueError) -> tuple[str, Any]:
    """A literal as a kind and its value:

    `bool`, `str`, `float`, `int` (its key and value), `null` (its type),
    `decimal` (unscaled value, precision, scale), `time`, `instant` and `tod`
    (microseconds), `date` (days), `interval` (months and microseconds),
    `list` and `struct` (their literals) and `emptyList` (its type)."""
    key = next((k for k in _LITERAL_KEYS if isinstance(lit, dict) and lit.get(k) is not None), None)
    if key is None:
        raise err(f"unsupported literal: {short(lit)}")
    v = lit[key]
    match key:
        case "boolean":
            if not isinstance(v, bool):
                raise err("malformed boolean literal")
            return "bool", v
        case "string":
            if not isinstance(v, str):
                raise err("malformed string literal")
            return "str", v
        case "fp32" | "fp64":
            f = (
                float(v)
                if isinstance(v, int | float) and not isinstance(v, bool)
                else parse_double(v)
                if isinstance(v, str)
                else None
            )
            if f is None:
                raise err(f"malformed floating-point literal {v!r}")
            return "float", f
        case "null" | "emptyList":
            return key, v.get("type", {"i64": {}}) if key == "emptyList" else v
        case "decimal":
            p, s = natural(v, "precision", err), natural(v, "scale", err)
            return "decimal", (_decimal(_req(v, "value", err), err), p, s)
        case "intervalDayToSecond":
            return "interval", (0, interval_micros(v, err))
        case "intervalYearToMonth":
            return "interval", (year_months(v, err), 0)
        case "intervalCompound":
            ym, ds = v.get("intervalYearToMonth"), v.get("intervalDayToSecond")
            months = 0 if ym is None else year_months(ym, err)
            return "interval", (months, 0 if ds is None else interval_micros(ds, err))
        case "precisionTimestamp" | "precisionTimestampTz":
            if natural(v, "precision", err) != 6:
                raise err("only microsecond timestamps are supported")
            return "time" if key == "precisionTimestamp" else "instant", integer(
                _req(v, "value", err), err
            )
        case "timestamp":
            return "time", integer(v, err)
        case "date":
            return "date", integer(v, err)
        case "precisionTime":
            p, value = natural(v, "precision", err), integer(_req(v, "value", err), err)
            if p > 6:  # as `Parse.lean` refuses it, whatever the value (#4354, T32)
                raise err("times finer than microseconds are not supported")
            return "tod", value * 10 ** (6 - p)
        case "time":
            return "tod", integer(v, err)
        case "list":
            return "list", v.get("values", [])
        case "struct":
            return "struct", v.get("fields", [])
    return "int", (key, integer(v, err))


def _req(j: dict, k: str, err: Err) -> Any:
    v = j.get(k) if isinstance(j, dict) else None
    if v is None:
        raise err(f"missing field '{k}' in {short(j)}")
    return v


def _decimal(s: str, err: Err) -> int:
    try:
        # Strict, as `Base64.decode` in Lean: a character outside the alphabet
        # is an error, not skipped (#4354, T31).
        raw = base64.b64decode(s, validate=True)
    except ValueError as e:
        raise err("malformed decimal literal") from e
    return int.from_bytes(raw, "little", signed=True) if raw else 0


def interval_micros(d: dict, err: Err = ValueError) -> int:
    """`intervalDayToSecond` in microseconds (`Parse.intervalMicros`)."""
    days = integer(d.get("days") or 0, err)
    secs = integer(d.get("seconds") or 0, err)
    sub = integer(d.get("subseconds") or 0, err)
    p = natural(d, "precision", err)
    # Lean's `Int` division rounds toward negative infinity here (`Int.div` is
    # `ediv` for a positive divisor), like Python's `//`.
    sub_us = sub // 10 ** (p - 6) if p >= 6 else sub * 10 ** (6 - p)
    return (days * 86400 + secs) * 1_000_000 + sub_us


def year_months(ym: dict, err: Err = ValueError) -> int:
    """`intervalYearToMonth` in months."""
    return 12 * integer(ym.get("years") or 0, err) + integer(ym.get("months") or 0, err)


# --- Regular expressions ----------------------------------------------------


_PLAIN_NOT = set("\\.+*?()|[]{}^$")
_ESCAPABLE = set("\\.+*?()|[]{}^$-dDwWsSnt")
_NOT_IN_CLASS = set("[]\\-&~^")


def class_edge_dashes(p: str) -> str:
    """`p` with each unescaped `-` that starts or ends a character class
    written `\\-`, as in `[a-z0-9-]`: a literal dash in RE2, Rust's regex and
    Java's, and in the subset `simple_regex` reads (#3131). Rust reads `--` in
    a class as a set difference, but `simple_regex` refuses those classes."""
    out: list[str] = []
    i, start = 0, None  # `start`: where the open class's items begin
    while i < len(p):
        c = p[i]
        if c == "\\" and i + 1 < len(p):
            out += [c, p[i + 1]]
            i += 2
            continue
        if start is None:
            if c == "[":
                start = i + 2 if p[i + 1 : i + 2] == "^" else i + 1
                out.append(p[i:start])
                i = start
                continue
        elif c == "]" and i > start:
            start = None
        elif c == "-" and (i == start or p[i + 1 : i + 2] == "]"):
            c = "\\-"
        out.append(c)
        i += 1
    return "".join(out)


def simple_regex(p: str) -> bool:
    """`Text.simpleRegex`: is `p` in the subset of patterns that compile in
    RE2 and Rust and that `core/Sverify/Core/Regex.lean` evaluates?"""

    def count(cs: str) -> tuple[int, str] | None:
        ds = cs[: len(cs) - len(cs.lstrip("0123456789"))]
        if not ds or len(ds) > 4 or int(ds) > 1000:
            return None
        return int(ds), cs[len(ds) :]

    def quantifier(cs: str) -> str | None:
        if cs[:1] in ("*", "+", "?") and cs:
            return cs[1:]
        if cs[:1] != "{":
            return cs
        c = count(cs[1:])
        if c is None:
            return None
        n, r = c
        if r[:1] == "}":
            return r[1:]
        if r[:2] == ",}":
            return r[2:]
        if r[:1] == ",":
            c2 = count(r[1:])
            if c2 is None:
                return None
            m, r = c2
            return r[1:] if r[:1] == "}" and n <= m else None
        return None

    def class_items(fuel: int, cs: str) -> str | None:
        while fuel > 0:
            fuel -= 1
            if not cs:
                return None
            if cs[0] == "]":
                return cs[1:]
            if cs[0] == "\\" and len(cs) > 1:
                if cs[1] not in "dDwWsS\\[]-^":
                    return None
                cs = cs[2:]
            elif len(cs) > 2 and cs[1] == "-":
                a, b = cs[0], cs[2]
                if not (a not in _NOT_IN_CLASS and b not in _NOT_IN_CLASS and a <= b):
                    return None
                cs = cs[3:]
            elif cs[0] not in _NOT_IN_CLASS:
                cs = cs[1:]
            else:
                return None
        return None

    def class_body(cs: str) -> str | None:
        if cs[:1] == "^":
            cs = cs[1:]
        if cs[:1] == "]":
            return None
        return class_items(len(cs) + 1, cs)

    def alternatives(fuel: int, cs: str) -> str | None:
        while fuel > 0:
            fuel -= 1
            r = sequence(fuel, cs)
            if r is None:
                return None
            if r[:1] != "|":
                return r
            cs = r[1:]
        return None

    def sequence(fuel: int, cs: str) -> str | None:
        while fuel > 0:
            fuel -= 1
            if not cs:
                return ""
            c = cs[0]
            if c in ")|":
                return cs
            if c in "^$":
                r: str | None = cs[1:]
            elif c == "\\" and len(cs) > 1:
                if cs[1] in "bB":
                    r = cs[2:]
                elif cs[1] in _ESCAPABLE:
                    r = quantifier(cs[2:])
                else:
                    return None
            elif c == ".":
                r = quantifier(cs[1:])
            elif c == "(":
                body = cs[3:] if cs[1:3] == "?:" else cs[1:]
                inner = alternatives(fuel, body)
                if inner is None or inner[:1] != ")":
                    return None
                r = quantifier(inner[1:])
            elif c == "[":
                b = class_body(cs[1:])
                r = None if b is None else quantifier(b)
            elif c not in _PLAIN_NOT:
                r = quantifier(cs[1:])
            else:
                return None
            if r is None:
                return None
            cs = r
        return None

    return len(p) <= 200 and alternatives(3 * len(p) + 3, p) == ""


def regex_groups(p: str, err: Err = ValueError) -> int:
    """The entries `regexp_match(s, p)` has on a match: its capture groups, or
    the whole match if there are none."""
    return max(capture_groups(p, err), 1)


def capture_groups(p: str, err: Err = ValueError) -> int:
    """The capture groups of the pattern `p` (`Text.regexGroups`), counted as
    `(` outside classes and escapes, but `(?:`; any other `(?` is refused,
    as `Text.simpleRegex` does."""
    groups, k, in_class = 0, 0, False
    while k < len(p):
        c = p[k]
        if c == "\\":
            k += 2
            continue
        if in_class:
            in_class = c != "]"
        elif c == "[":
            in_class = True
            # A `]` right after `[` or `[^` is a literal member.
            if p[k + 1 : k + 2] == "^":
                k += 1
            if p[k + 1 : k + 2] == "]":
                k += 1
        elif c == "(":
            if p[k + 1 : k + 3] == "?:":
                # Non-capturing.
                k += 1
            elif p[k + 1 : k + 2] == "?":
                raise err(f"regular expressions with '(?' are not supported: {p!r}")
            else:
                groups += 1
        k += 1
    return groups


def unicode_classes(p: str) -> bool:
    """Does the pattern use `\\d`, `\\w`, `\\s` or `\\b` (or their negations)?
    Rust's are Unicode classes; RE2's (DuckDB), Java's (Spark) and Snowflake's
    are ASCII-only, so they agree on ASCII text only (`Text.classesDiffer`)."""
    i = 0
    while i < len(p):
        if p[i] == "\\" and i + 1 < len(p):
            if p[i + 1] in "dDwWsSbB":
                return True
            i += 2
        else:
            i += 1
    return False


class _Read(Exception):
    """A column that was to be left out is read, or may be."""


#: The joins whose columns are those of both sides, and of the left one alone.
_BOTH = {"JOIN_TYPE_INNER", "JOIN_TYPE_LEFT", "JOIN_TYPE_RIGHT", "JOIN_TYPE_OUTER"}
_LEFT = {"JOIN_TYPE_LEFT_SEMI", "JOIN_TYPE_LEFT_ANTI"}

_Places = list[int | None]
"""The new place of each column of a relation, None for one left out."""


def without_last(plan: Mapping[str, Any], drop: Mapping[str, int], *, bare: bool) -> dict | None:
    """The written plan as it would be if the last `drop[t]` columns of each
    table `t` weren't there; None where the plan reads one, outputs one, or
    holds a relation this doesn't know. With `bare`, a projection that only
    left those columns out goes with them."""

    def moved(node: Any, places: _Places) -> Any:
        """The expressions in `node`, over columns at their new places."""
        if isinstance(node, list):
            return [moved(x, places) for x in node]
        if not isinstance(node, dict):
            return node
        if "subquery" in node:
            raise _Read
        ref = node.get("selection")
        if ref is None or "lambdaParameterReference" in ref:
            return {k: moved(v, places) for k, v in node.items()}
        field = (ref.get("directReference") or {}).get("structField")
        if "expression" in ref:  # a field of a value computed in place
            return {"selection": {**ref, "expression": moved(ref["expression"], places)}}
        if "rootReference" not in ref or field is None:
            raise _Read
        if (at := places[field.get("field", 0)]) is None:
            raise _Read
        return {"selection": {**ref, "directReference": {"structField": {**field, "field": at}}}}

    def over(body: dict, places: _Places, *inputs: str) -> dict:
        return {k: v if k in inputs else moved(v, places) for k, v in body.items()}

    def read(body: dict) -> tuple[dict, _Places]:
        schema = body["baseSchema"]
        types = (schema.get("struct") or {}).get("types", [])
        names = (body.get("namedTable") or {}).get("names") or [""]
        kept = len(types) - (drop.get(names[0], 0) if len(names) == 1 else 0)
        if kept < len(types):
            if set(body) != {"baseSchema", "namedTable"}:
                raise _Read
            struct = {**schema["struct"], "types": types[:kept]}
            flat = schema["names"][: sum(1 + nested_names(t) for t in types[:kept])]
            body = {**body, "baseSchema": {**schema, "names": flat, "struct": struct}}
        return body, [i if i < kept else None for i in range(len(types))]

    def project(body: dict) -> tuple[dict, _Places]:
        inner, places = rel(body["input"])
        exprs, given = [], list(places)
        width = sum(p is not None for p in places)
        for e in body.get("expressions", []):
            ref = e.get("selection") or {}
            field = (ref.get("directReference") or {}).get("structField") or {}
            column = "rootReference" in ref and "child" not in field
            if column and places[field.get("field", 0)] is None:
                given.append(None)  # a column carried along
                continue
            given.append(width + len(exprs))
            exprs.append(moved(e, places))
        out = {**body, "input": inner, "expressions": exprs}
        common = body.get("common") or {}
        if "emit" not in common:
            return {"project": out}, given
        mapped = [given[i] for i in common["emit"].get("outputMapping", [])]
        emit = [p for p in mapped if p is not None]
        new, now = [], 0
        for p in mapped:
            new.append(None if p is None else now)
            now += p is not None
        if bare and None in places and not exprs and emit == list(range(width)):
            return inner, new
        out["common"] = {**common, "emit": {**common["emit"], "outputMapping": emit}}
        return {"project": out}, new

    def rel(node: Mapping[str, Any]) -> tuple[dict, _Places]:
        ((kind, body),) = node.items()
        if kind != "project" and "emit" in (body.get("common") or {}):
            raise _Read
        if kind == "read":
            body, places = read(body)
            return {"read": body}, places
        if kind == "project":
            return project(body)
        if kind in ("filter", "sort", "fetch"):
            inner, places = rel(body["input"])
            return {kind: {**over(body, places, "input"), "input": inner}}, places
        if kind in ("join", "cross"):
            (left, a), (right, b) = rel(body["left"]), rel(body["right"])
            width = sum(p is not None for p in a)
            places = a + [None if p is None else width + p for p in b]
            out = {**over(body, places, "left", "right"), "left": left, "right": right}
            if kind == "join" and body.get("type") in _LEFT:
                return {kind: out}, a
            if kind == "join" and body.get("type") not in _BOTH:
                raise _Read
            return {kind: out}, places
        if kind == "aggregate" and len(body.get("groupings", [])) <= 1:
            if any("groupingExpressions" in g for g in body.get("groupings", [])):
                raise _Read  # the older form
            inner, places = rel(body["input"])
            n = len(body.get("groupingExpressions", [])) + len(body.get("measures", []))
            out = {**over(body, places, "input", "groupings"), "input": inner}
            return {kind: out}, list(range(n))
        if kind == "set":
            done = [rel(i) for i in body["inputs"]]
            if any(None in places for _, places in done):
                raise _Read
            return {kind: {**body, "inputs": [i for i, _ in done]}}, done[0][1]
        raise _Read

    try:
        (relation,) = plan["relations"]
        root = relation["root"]
        inner, places = rel(root["input"])
    except (_Read, RecursionError):
        return None
    if None in places:
        return None
    return {**plan, "relations": [{**relation, "root": {**root, "input": inner}}]}


def unread_last(plan: Mapping[str, Any]) -> dict[str, int]:
    """How many of each table's last columns the written plan doesn't read:
    what `without_last` can leave out."""
    widths: dict[str, int] = {}
    for o in objects(plan):
        names = (o.get("namedTable") or {}).get("names") or ()
        if len(names) == 1:
            widths[names[0]] = len(column_names(o.get("baseSchema") or {}))
    found = {}
    for t, width in widths.items():
        n = 0
        while n + 1 < width and without_last(plan, {t: n + 1}, bare=False) is not None:
            n += 1
        if n:
            found[t] = n
    return found
