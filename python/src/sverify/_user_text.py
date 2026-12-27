"""Lean's expressions in the user's terms (#655): column names for the
positional `$i`, and the Ibis or SQL operator for Lean's (`/.`, `DOUBLE(…)`).

Internal: not part of sverify's public API.

The checker names an operation by `Expr.render` (`core/Sverify/Core/Pretty.lean`),
where `$i` is the i-th column of the input of the relation the operation is
in. The plan (Substrait protobuf JSON) says which columns each relation's
input has: `columns` walks it, and `named` names `$i` where every
relation that reads all of the expression's columns gives them the same
names. Where it cannot tell, the expression keeps Lean's notation.
"""

from __future__ import annotations

import difflib
import json
import math
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal

from sverify import _plan_read

Dialect = Literal["ibis", "sql"]


def closest(name: object, known: Collection[str]) -> str | None:
    """The name in `known` closest to `name` (ignoring case), or None when
    none is close."""
    lower = {k.lower(): k for k in known}
    close = difflib.get_close_matches(str(name).lower(), lower, n=1)
    return lower[close[0]] if close else None


def did_you_mean(name: object, known: Collection[str]) -> str:
    """`"; did you mean 'x'?"` for the closest name, or `""`."""
    near = closest(name, known)
    return f"; did you mean {near!r}?" if near else ""


#: The relation types whose output is their input's columns, unchanged.
_PASS = ("filter", "sort", "fetch")


def _refs(node: Any, out: set[int]) -> None:
    """The input columns an expression reads (`selection` from the root)."""
    if isinstance(node, dict):
        sel = node.get("selection")
        if isinstance(sel, dict) and "rootReference" in sel:
            f = ((sel.get("directReference") or {}).get("structField") or {}).get("field", 0)
            out.add(int(f))
        for v in node.values():
            _refs(v, out)
    elif isinstance(node, list):
        for v in node:
            _refs(v, out)


def _field(e: Any) -> int | None:
    """The column an expression is, if it is one (through casts)."""
    while isinstance(e, dict) and "cast" in e:
        e = e["cast"].get("input")
    sel = e.get("selection") if isinstance(e, dict) else None
    if isinstance(sel, dict) and "rootReference" in sel:
        return int(((sel.get("directReference") or {}).get("structField") or {}).get("field", 0))
    return None


_INTS = ("i8", "i16", "i32", "i64")


@dataclass(frozen=True)
class _Call:
    """An aggregate's call in the plan: a measure's, or a window's."""

    fn: str
    arg: Any
    """What it adds up, without the lift's guard (`_unguarded`)."""
    double: bool | None
    """Whether its result is a double, None where the plan doesn't say."""
    out: Any
    """The column it computes (`_Slot`), None for a call inside an expression."""
    guarded: bool
    """Whether the plan has the lift's guard around `arg`."""
    text: str | None
    """`arg` as Lean prints it (`_lean`), None where that isn't known."""
    reads: frozenset[int]
    """The input columns `arg` reads."""


Seen = list[tuple[list[Any], set[int], list[_Call], set[tuple[int | str | None, ...]]]]


def _int_text(lit: Mapping[str, Any]) -> str | None:
    """An integer literal's value as text, None for any other literal."""
    return next((str(int(v)) for k in _INTS if (v := lit.get(k)) is not None), None)


def _operand(e: Any) -> int | str | None | Literal[False]:
    """A call's operand: its column, a literal (through casts) as its integer
    text, or None for another literal, or False for anything else."""
    f = _field(e)
    if f is not None:
        return f
    while isinstance(e, dict) and "cast" in e:
        e = e["cast"].get("input")
    if not isinstance(e, dict) or "literal" not in e:
        return False
    return _int_text(e["literal"])


def _pairs(node: Any, out: set[tuple[int | str | None, ...]]) -> None:
    """The operands of each function call in an expression whose arguments
    are all columns or literals, with at least one column: `($1 - $3)` is
    `(1, 3)` and `($1 * 2)` is `(1, "2")`: a literal is its integer text (None
    for any other), which tells one call from the same call in another relation."""
    if isinstance(node, dict):
        fn = node.get("scalarFunction")
        if isinstance(fn, dict):
            args = [_operand((a or {}).get("value")) for a in fn.get("arguments") or []]
            if args and all(a is not False for a in args) and any(type(a) is int for a in args):
                out.add(tuple(args))  # type: ignore[arg-type]
        for v in node.values():
            _pairs(v, out)
    elif isinstance(node, list):
        for v in node:
            _pairs(v, out)


class _Slot:
    """A column a relation computes: named once the plan's output names show
    that it reaches the output unchanged (`columns`)."""

    __slots__ = ("fallback", "name")

    def __init__(self) -> None:
        self.name: str | None = None
        self.fallback: str | None = None
        """What a measure computes (`sum(amount)`), used while the output's
        name for the column is not known."""


def _name(v: Any) -> str | None:
    if isinstance(v, _Slot):
        return v.name if v.name is not None else v.fallback
    return v


def _measure_slot(m: Any, inp: list[Any], fns: Mapping[int, str]) -> _Slot:
    """The column an aggregate's measure computes, named by the measure
    (`sum(amount)`) when it is one call on a named column, so that a later
    expression over it reads `sum(amount) * 2`."""
    slot = _Slot()
    fn = (m or {}).get("measure") or {}
    args = fn.get("arguments") or []
    base = _plan_read.base_name(fns.get(fn.get("functionReference", 0), "?"))
    if not args and base == "count":
        slot.fallback = "count(*)"
    elif len(args) == 1:
        column = _call_text(_unguarded(args[0].get("value"), fns), inp, fns)
        if column is not None:
            slot.fallback = f"{_AGG_NAMES.get(base, base)}({_strip(column)})"
    return slot


def _unguarded(e: Any, fns: Mapping[int, str]) -> Any:
    """`x` of `IF x < +inf THEN x ELSE NULL`, the guard a lift puts around what a `SUM` or
    `AVG` of doubles adds up; any other expression as it is."""
    match e:
        case {"ifThen": {"ifs": [{"if": {"scalarFunction": test}, "then": x}], "else": no}} if (
            _plan_read.base_name(fns.get(test.get("functionReference", 0), "?")) == "lt"
        ):
            args = [(a or {}).get("value") for a in test.get("arguments") or []]
            if len(args) == 2 and args[0] == x and "null" in (no.get("literal") or {}):
                bound = (args[1] or {}).get("literal") or {}
                if any(k in ("fp32", "fp64") and float(v) == math.inf for k, v in bound.items()):
                    return x
    return e


def _windows(node: Any) -> list[dict]:
    """The window functions an expression holds."""
    if isinstance(node, list):
        return [w for v in node for w in _windows(v)]
    if not isinstance(node, dict):
        return []
    own = [node["windowFunction"]] if isinstance(node.get("windowFunction"), dict) else []
    return own + [w for v in node.values() for w in _windows(v)]


#: The operators and functions `_lean` prints, by Substrait's name: for doubles, the
#: arithmetic has a dot after it.
_LEAN_ARITH = {"add": "+", "subtract": "-", "multiply": "*", "divide": "/", "modulus": "%"}
_LEAN_BINARY = {"equal": "=", "lt": "<", "and": "AND", "or": "OR"}
_LEAN_UNARY = {"not": "NOT", "is_null": "IS_NULL", "char_length": "LENGTH"}

_QUOTED = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", "\r": "\\r"}


def _lean(e: Any, fns: Mapping[int, str]) -> str | None:
    """An expression of the plan as `Expr.render` prints it, None where this doesn't know.
    It is only compared with the checker's text, so a form it gets wrong matches nothing."""
    if not isinstance(e, dict):
        return None
    if "selection" in e:
        return None if (f := _field(e)) is None else f"${f}"
    if isinstance(lit := e.get("literal"), dict):
        return _lean_literal(lit)
    if isinstance(cast := e.get("cast"), dict):
        inner, to = cast.get("input"), cast.get("type") or {}
        x = _lean(inner, fns)
        if x is not None and "fp64" in to:
            return f"DOUBLE({x})"
        return x if "literal" in (inner or {}) and not to.keys().isdisjoint(_INTS) else None
    if isinstance(cases := e.get("ifThen"), dict):
        out = _lean(cases.get("else"), fns)
        for c in reversed(cases.get("ifs") or []):
            test, then = _lean(c.get("if"), fns), _lean(c.get("then"), fns)
            if test is None or then is None or out is None:
                return None
            out = f"IF {test} THEN {then} ELSE {out}"
        return out
    if isinstance(among := e.get("singularOrList"), dict):
        x = _lean(among.get("value"), fns)
        options = [_lean(o, fns) for o in among.get("options") or []]
        if x is None or None in options:
            return None
        return _folded("OR", [f"({x} = {o})" for o in options])
    if not isinstance(fn := e.get("scalarFunction"), dict):
        return None
    name = _plan_read.base_name(fns.get(fn.get("functionReference", 0), "?"))
    texts = [_lean((a or {}).get("value"), fns) for a in fn.get("arguments") or []]
    args = [t for t in texts if t is not None]
    if len(args) != len(texts):
        return None
    kind = next(iter(fn.get("outputType") or {}), "")
    if len(args) == 1:
        if name == "negate":
            return f"{'-.' if kind == 'fp64' else '-'}({args[0]})"
        if name == "is_not_null":
            return f"NOT(IS_NULL({args[0]}))"
        return f"{op}({args[0]})" if (op := _LEAN_UNARY.get(name)) else None
    if name in ("and", "or"):
        return _folded(_LEAN_BINARY[name], args)
    if len(args) != 2:
        return None
    a, b = args
    if name == "gt":
        return f"({b} < {a})"
    if name in ("gte", "lte", "not_equal"):
        x = {"gte": f"({a} < {b})", "lte": f"({b} < {a})", "not_equal": f"({a} = {b})"}[name]
        return f"NOT({x})"
    if name == "coalesce":
        return f"IF NOT(IS_NULL({a})) THEN {a} ELSE {b}"
    if (op := _LEAN_BINARY.get(name)) is not None:
        return f"({a} {op} {b})"
    if (op := _LEAN_ARITH.get(name)) is None:
        return None
    if kind in _INTS and kind != "i64":
        return f"WRAP{kind[1:]}(({a} {op} {b}))"
    return f"({a} {op}{'.' if kind == 'fp64' else ''} {b})"


def _folded(op: str, args: list[str]) -> str | None:
    """`((a op b) op c)`."""
    if not args:
        return None
    out = args[0]
    for x in args[1:]:
        out = f"({out} {op} {x})"
    return out


def _lean_literal(lit: Mapping[str, Any]) -> str | None:
    """A literal as `Value.render` prints it, None for a kind this doesn't know."""
    if (n := _int_text(lit)) is not None:
        return n
    if "null" in lit:
        return "NULL"
    if isinstance(b := lit.get("boolean"), bool):
        return "true" if b else "false"
    if isinstance(t := lit.get("string"), str):
        return '"' + "".join(_QUOTED.get(c, c) for c in t) + '"'
    if (v := lit.get("fp64")) is None:
        return None
    f = float(v)
    if math.isnan(f):
        return "NaNd"
    return f"{f}d" if math.isinf(f) else f"{f:.6f}d"


#: The arithmetic a column computed on the way is shown as, in Lean's notation
#: (`pretty` turns it into the user's): the same for integers and doubles.
_ARITH = {"add": "+", "subtract": "-", "multiply": "*"}


def _call_text(e: Any, inp: list[Any], fns: Mapping[int, str]) -> str | None:
    """A column an earlier relation computes that does not reach the output,
    as what it computes (`(amount * 2)`): arithmetic over named columns and
    integer literals; None for anything else."""
    e = _unguarded(e, fns)
    while isinstance(e, dict) and "cast" in e:  # the widening Ibis writes around a literal
        e = e["cast"].get("input")
    if (f := _field(e)) is not None:
        return _name(inp[f]) if f < len(inp) else None
    if not isinstance(e, dict):
        return None
    lit = e.get("literal")
    if isinstance(lit, dict):
        return _int_text(lit)
    fn = e.get("scalarFunction")
    if not isinstance(fn, dict):
        return None
    op = _ARITH.get(_plan_read.base_name(fns.get(fn.get("functionReference", 0), "?")))
    args = [_call_text((a or {}).get("value"), inp, fns) for a in fn.get("arguments") or []]
    if op is None or len(args) != 2 or None in args:
        return None
    return f"({args[0]} {op} {args[1]})"


def _settled(v: Any) -> str | None:
    """The name of a column that is certain: a table's, or the output's."""
    return v.name if isinstance(v, _Slot) else v


#: The aggregates whose result `Rel.Allowed` leaves open, neither sorting nor
#: order-free (`Measure.closedB`): the quantiles, `bit_*` and black boxes.
#: Only for naming them; whether a plan has one is the checker's `"closed"`.
_OPEN_MEASURES = ("quantile", "median", "percentile", "bit_")


def columns(
    plan: Mapping[str, Any],
    opened: list[tuple[str, bool]] | None = None,
    boxes: frozenset[str] = frozenset(),
) -> Seen:
    """Each relation that computes expressions, as its input's column names
    (None where unknown), the input columns its expressions read, and the
    aggregates and window functions it calls. `opened`, where
    given, gets each open measure as `(quantile_cont(x), False)`: one of
    `_OPEN_MEASURES`, or a black box in `boxes`, marked True."""
    fns = _plan_read.function_names(plan)
    out: Seen = []

    def emit(rel: dict, names: list[Any]) -> list[Any]:
        mapping = ((rel.get("common") or {}).get("emit") or {}).get("outputMapping")
        if mapping is None:
            return names
        return [names[i] if i < len(names) else _Slot() for i in mapping]

    def call(fn: dict, out: Any) -> _Call | None:
        args = fn.get("arguments") or []
        if len(args) != 1:
            return None
        base = _plan_read.base_name(fns.get(fn.get("functionReference", 0), "?"))
        kind = next(iter(fn.get("outputType") or {}), None)
        written = (args[0] or {}).get("value")
        arg = _unguarded(written, fns)
        reads: set[int] = set()
        _refs(arg, reads)
        double = None if kind is None else kind.startswith("fp")
        guarded = arg is not written
        return _Call(base, arg, double, out, guarded, _lean(arg, fns), frozenset(reads))

    def record(inp: list[Any] | None, exprs: Any, calls: Iterable[_Call | None] = ()) -> None:
        reads: set[int] = set()
        _refs(exprs, reads)
        pairs: set[tuple[int | str | None, ...]] = set()
        _pairs(exprs, pairs)
        # An input whose names are not known is kept, as `[]`: a relation
        # that reads the columns makes their names ambiguous.
        out.append((inp or [], reads, [c for c in calls if c is not None], pairs))

    def at(inp: list[Any] | None, e: Any) -> Any:
        if inp is None:
            return _Slot()
        f = _field(e)
        if f is not None:
            return inp[f] if f < len(inp) else _Slot()
        # A window function over columns: `lag(ts)`, `sum(new_session)`.
        win = e.get("windowFunction") if isinstance(e, dict) else None
        if isinstance(win, dict):
            name = _plan_read.base_name(fns.get(win.get("functionReference", 0), "?"))
            slot = _Slot()
            args = []
            for a in win.get("arguments") or []:
                v = a.get("value") if isinstance(a, dict) else None
                if (g := _field(v)) is not None and g < len(inp) and _settled(inp[g]) is not None:
                    args.append(_settled(inp[g]))
                elif isinstance(v, dict) and "literal" in v:
                    continue
                else:
                    text = _call_text(v, inp, fns)
                    if text is not None and len(win.get("arguments") or []) == 1:
                        slot.fallback = f"{_AGG_NAMES.get(name, name)}({_strip(text)})"
                    return slot
            return f"{name}({', '.join(args)})"  # type: ignore[arg-type]
        slot = _Slot()
        slot.fallback = _call_text(e, inp, fns)
        return slot

    def walk(node: Any) -> list[Any] | None:
        if not isinstance(node, dict) or len(node) != 1:
            return None
        kind, rel = next(iter(node.items()))
        if not isinstance(rel, dict):
            return None
        if kind == "read":
            names: list[Any] = _plan_read.column_names(rel.get("baseSchema") or {})
            return emit(rel, names)
        if kind in ("join", "cross"):
            left, right = walk(rel.get("left")), walk(rel.get("right"))
            joined = None if left is None or right is None else left + right
            if "expression" in rel:
                record(joined, rel["expression"])
            return None if joined is None else emit(rel, joined)
        if kind == "set":
            ins = [walk(i) for i in rel.get("inputs") or []]
            return None if not ins or ins[0] is None else emit(rel, ins[0])
        inp = walk(rel.get("input"))
        if kind in _PASS:
            if kind == "filter":
                record(inp, rel.get("condition"))
            elif kind == "sort":
                record(inp, rel.get("sorts"))
            return None if inp is None else emit(rel, inp)
        if kind == "project":
            exprs = rel.get("expressions") or []
            computed = [at(inp, e) for e in exprs]
            own = {id(e.get("windowFunction")): v for e, v in zip(exprs, computed, strict=True)}
            record(inp, exprs, [call(w, own.get(id(w))) for w in _windows(exprs)])
            return None if inp is None else emit(rel, inp + computed)
        if kind == "aggregate":
            slots = [_measure_slot(m, inp or [], fns) for m in rel.get("measures") or []]
            calls = []
            for m, slot in zip(rel.get("measures") or [], slots, strict=True):
                fn = (m or {}).get("measure") or {}
                args = fn.get("arguments") or []
                calls.append(call(fn, slot))
                base = _plan_read.base_name(fns.get(fn.get("functionReference", 0), "?"))
                if opened is not None and (base.startswith(_OPEN_MEASURES) or base in boxes):
                    f = _field(args[0].get("value")) if args else None
                    col = (
                        _name(inp[f])
                        if inp is not None and f is not None and f < len(inp)
                        else None
                    )
                    opened.append((f"{base}({col})" if col else base, base in boxes))
            record(inp, {k: v for k, v in rel.items() if k != "input"}, calls)
            keys = [at(inp, g) for g in rel.get("groupingExpressions") or []]
            if not rel.get("groupingExpressions"):
                keys = [
                    at(inp, e)
                    for g in rel.get("groupings") or []
                    for e in g.get("groupingExpressions") or []
                ]
            return emit(rel, keys + slots)
        # Windows, unnests, extensions: their expressions are read, but what
        # they output is not followed.
        windows = [call(w, None) for w in rel.get("windowFunctions") or []]
        record(inp, {k: v for k, v in rel.items() if k != "input"}, windows)
        return None

    text = json.dumps(plan)
    if '"subquery"' in text or '"lambda"' in text:
        # Relations inside expressions are not walked, and a lambda's body
        # numbers its parameters as Lean numbers columns: no name is sure.
        return [([], set(range(10_000)), [], set())]
    for r in plan.get("relations") or []:
        root = r.get("root") or {}
        names = walk(root.get("input") or r.get("rel") or {})
        # A column computed on the way that reaches the output unchanged has
        # the output's name.
        for v, name in zip(names or [], root.get("names") or [], strict=False):
            if isinstance(v, _Slot) and v.name is None:
                v.name = name
    return out


_FIELD = re.compile(r"\$(\d+)")
_OPERAND = r"\$\d+|-?\d+(?:\.\d+)?"


def _names(expr: str, seen: Seen) -> tuple[dict[int, str], list[_Call]] | None:
    """The names of the columns `expr` reads, where every relation that
    reads them all agrees, with that relation's aggregates."""
    wanted = {int(i) for i in _FIELD.findall(expr)}
    if not wanted:
        return {}, []
    candidates = [x for x in seen if wanted <= x[1]]
    # A call on columns and literals (`($1 - $3)`, `($1 * 2)`) is in a relation
    # that makes it.
    calls = {
        tuple(
            int(t[1:]) if t[0] == "$" else t if re.fullmatch(r"-?\d+", t) else None
            for t in (m[0], m[2])
        )
        for m in re.findall(rf"\(({_OPERAND}) (\S+) ({_OPERAND})\)", expr)
        if m[0][0] == "$" or m[2][0] == "$"
    }
    if calls and (making := [x for x in candidates if calls & x[3]]):
        candidates = making
    found: list[tuple[dict[int, str], list[_Call]]] = []
    for names, _reads, aggregates, _calls in candidates:
        if any(i >= len(names) or _name(names[i]) is None for i in wanted):
            return None
        found.append(({i: _name(names[i]) for i in wanted}, aggregates))  # type: ignore[misc]
    if not found or any(f[0] != found[0][0] for f in found):
        return None
    return found[0]


def past_lambdas(expr: str, d: int) -> str:
    """`expr` (Lean's notation) from under `d` lambdas, whose elements are its
    first `d` columns: `$i` counts the row's columns again, and a list's element
    is `element`, or `x0` (the outermost) to `x{d-1}` where lambdas nest."""

    def name(m: re.Match[str]) -> str:
        i = int(m[1])
        if i >= d:
            return f"${i - d}"
        return "element" if d == 1 else f"x{d - 1 - i}"

    return _FIELD.sub(name, expr) if d else expr


#: Lean's binary operators (`Functions.prettyOf`) as the user writes them.
_OPS: dict[Dialect, dict[str, str]] = {
    "ibis": {
        "/.": "/", "/": "//", "/ROUND": "/", "*.": "*", "+.": "+", "-.": "-",
        "%.": "%", "^.": "**", "^": "**", "=": "==", "AND": "&", "OR": "|", "||": "+",
    },
    "sql": {
        "/.": "/", "/ROUND": "/", "*.": "*", "+.": "+", "-.": "-", "%.": "%", "^.": "^",
    },
}  # fmt: skip


def _strip(s: str) -> str:
    """`s` without the parentheses around the whole of it."""
    while s.startswith("(") and s.endswith(")"):
        depth = 0
        for i, c in enumerate(s):
            depth += c == "("
            depth -= c == ")"
            if depth == 0 and i < len(s) - 1:
                return s
        s = s[1:-1]
    return s


#: The lift's guard (`_unguarded`) as Lean prints it.
_GUARD = re.compile(r"IF \((?P<x>.+) < infd\) THEN (?P=x) ELSE NULL")

#: What the lift writes around a `SUM` or `AVG` of doubles for a NaN or an infinity among its
#: values, as `named` prints it: the user wrote the aggregate at its end.
_SPECIALS = re.compile(
    r"IF \(max\((?P<x>.+)\) = NaNd\) THEN NaNd ELSE IF .+ THEN NaNd ELSE "
    r"IF \(max\((?P=x)\) = infd\) THEN infd ELSE (?P<sum>.+)"
)

#: A conditional around what an aggregate adds up.
_IF = re.compile(r"IF (?P<test>.+) THEN (?P<then>.+) ELSE (?P<no>.+)")

#: What only the plan writes: a type in a function's name, a conditional, a special double.
_INTERNAL = re.compile(r"\w*DECIMAL_\d|\bIF |\binfd\b|\bNaNd\b|\$\d")


#: What the lift writes before an operation on doubles whose NaN has another sign or cause in
#: the engine: `IF ((a = infd) …) THEN NaNd ELSE a / b`.
_NAN_CASE = re.compile(r"IF \((?:(?! THEN ).)*\binfd\b(?:(?! THEN ).)*\) THEN NaNd ELSE (?P<x>.+)")

#: A string literal as Lean prints it.
_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')


def aggregate(
    expr: str,
    seen: Seen,
    double: bool,
    dialect: Dialect = "ibis",
    text: Callable[[str], str] = str,
) -> str | None:
    """The aggregates that add up `expr` (Lean's notation), as the user wrote them:
    `sum(amount)`, `sum(n * 2)`. Several over the same expression are joined by " or ", in the
    plan's order: the checker gives their issues once. One that can't be written so, or whose
    columns have no name, is named by the output's column it feeds. `double` says whether the
    issue is about doubles, and `text` prints an expression whose columns are named. None where
    it isn't sure that an aggregate adds this up, or which function it has."""
    guard = _GUARD.fullmatch(expr)
    if guard:
        expr = guard["x"]
    # A string may hold anything, also `$1` or ` THEN `: it is out of the way until the end.
    strings = [m[0] for m in _STRING.finditer(expr)]
    plain = _STRING.sub('""', expr)
    fields = {int(i) for i in _FIELD.findall(plain)}
    bare = _FIELD.fullmatch(expr) is not None
    if not fields or " PAIR " in plain:
        return None
    calls = [
        (names, c)
        for names, _reads, cs, _pairs in seen
        for c in cs
        if c.fn not in _NO_OVERFLOW
        and not (c.fn == "sum" and c.double is (not double))
        and (c.guarded or not guard)
    ]
    of = [(ns, c) for ns, c in calls if (_field(c.arg) in fields if bare else c.text == expr)]
    if not of and not bare:
        # An operation on doubles may overflow without a SUM; a SUM's issue, or the lift's
        # guard, comes from an aggregate. It is one that reads these columns.
        if double and not guard:
            return None
        of = [(ns, c) for ns, c in calls if c.reads == fields]
        if len({c.fn for _, c in of}) > 1 and any(c.arg != of[0][1].arg for _, c in of):
            return None
    while m := _NAN_CASE.fullmatch(plain):
        plain = m["x"]
    plain = _drop_implicit_casts(plain, _WRAP)
    kept = strings[len(strings) - plain.count('""') :] if plain.count('""') else []
    found: list[str] = []
    for names, c in of:
        own = None
        if all(i < len(names) and _name(names[i]) is not None for i in fields):
            inner = _FIELD.sub(lambda m, ns=names: str(_name(ns[int(m[1])])), plain)
            own = f"{_AGG_NAMES.get(c.fn, c.fn)}({_case(inner, dialect, text)})"
        if (own is None or _INTERNAL.search(own)) and isinstance(c.out, _Slot) and c.out.name:
            if any(c.arg != d.arg for _, d in of):
                return None  # which of them feeds this column isn't sure
            own = f"the column {c.out.name}"
        if own is None:
            return None
        found.append(own)
    out = " or ".join(dict.fromkeys(found))
    if dialect == "sql":
        out = _sql_avg(out)
    quoted = iter(kept * max(1, len(set(found))))
    return re.sub('""', lambda _: _string(next(quoted, '""'), dialect), out) or None


def _string(s: str, dialect: Dialect) -> str:
    """A string literal of Lean's as the user writes it."""
    if dialect == "ibis":
        return s
    plain = {v: k for k, v in _QUOTED.items()}
    s = re.sub(r"\\.", lambda m: plain.get(m[0], m[0]), s[1:-1])
    return "'" + s.replace("'", "''") + "'"


def _sql_avg(s: str) -> str:
    """`s` with SQL's name of Ibis's `mean`."""
    return re.sub(r"\bmean\(", "avg(", s)


def _case(e: str, dialect: Dialect, text: Callable[[str], str]) -> str:
    """`text(e)`, with a conditional as the user writes it."""
    m = _IF.fullmatch(e)
    if m is None or e.count("IF ") > 1 or e.count(" THEN ") > 1:
        return text(e)
    test, then = re.sub(r"\bNOT\(\(([^()]*)\)\)", r"NOT(\1)", text(m["test"])), text(m["then"])
    no = None if m["no"] == "NULL" else text(m["no"])
    if dialect == "ibis":
        return f"ibis.cases(({test}, {then}){'' if no is None else f', else_={no}'})"
    return f"CASE WHEN {test} THEN {then}{'' if no is None else f' ELSE {no}'} END"


#: Aggregates that cannot leave their argument's range.
_NO_OVERFLOW = frozenset({"min", "max", "count", "first", "last", "any_value", "mode"})

#: Substrait's names of aggregates where Ibis's differ.
_AGG_NAMES = {"avg": "mean", "std_dev": "std", "variance": "var"}


def named(expr: str, plan: Mapping[str, Any] | None, seen: Seen | None = None) -> str | None:
    """`expr` (Lean's notation) with column names for `$i`, Lean's operators
    kept; None where the plan does not say which columns it reads."""
    if plan is None:
        return None
    seen = columns(plan) if seen is None else seen
    found = _names(expr, seen)
    if found is None:
        return None
    names, calls = found
    # A bare column an aggregate adds up is named by its measure: `sum(x)`.
    m = _FIELD.fullmatch(expr)
    fns = [c.fn for c in calls if _field(c.arg) == int(m[1])] if m else []
    if m and len(fns) == 1:
        f = fns[0]
        return f"{_AGG_NAMES.get(f, f)}({names[int(m[1])]})"
    text = _FIELD.sub(lambda m: names[int(m[1])], expr)
    return m["sum"] if (m := _SPECIALS.fullmatch(_strip(text))) else text


def _decimal(dialect: Dialect, x: str, p: str, s: str) -> str:
    if dialect == "ibis":
        return f"{x}.cast('decimal({p}, {s})')"
    return f"CAST({x} AS DECIMAL({p}, {s}))"


_IMPLICIT_CAST = re.compile(r"\b(?:DOUBLE|AS_DECIMAL_\d+_\d+)\(")


#: An operation's result at its type's width, which an aggregate's name leaves out.
_WRAP = re.compile(r"\bWRAP\d+\(")


def _drop_implicit_casts(s: str, cast: re.Pattern[str] = _IMPLICIT_CAST) -> str:
    """`s` without the casts the user did not write (`DOUBLE(x)`,
    `AS_DECIMAL_p_s(x)`), whatever the argument holds: `DOUBLE(sum(x))` too."""
    while m := cast.search(s):
        depth = 1
        i = m.end()
        while i < len(s) and depth:
            depth += (s[i] == "(") - (s[i] == ")")
            i += 1
        if depth:  # unbalanced: leave it
            break
        s = s[: m.start()] + s[m.end() : i - 1] + s[i:]
    return s


#: A double as Lean prints it (`%f`, six decimals, and a `d`): `3.000000d`,
#: or `1e302` as its 303 digits (#885, #1997). A decimal literal has no
#: `d`, and its digits are its scale.
_LEAN_DOUBLE = re.compile(r"(?<![\w.])(\d+\.\d+)d\b")


#: From 2^33 on a double's spacing is at least 2^-19 > 1e-6, so a fraction
#: would show in `%f`'s six decimals: `.000000` there means integral.
_SIX_DECIMALS_EXACT = 2.0**33


def _number(v: Any) -> float | None:
    """A literal's value as a double; None where it is not a finite number.
    An `i64` is a string in the plan's JSON."""
    try:
        f = float(v) if isinstance(v, (int, float, str)) else None
    except ValueError:
        return None
    return f if f is not None and math.isfinite(f) else None


#: The keys of a numeric literal in a plan's JSON.
_NUMERIC = frozenset(("fp64", "i8", "i16", "i32", "i64"))


def plan_doubles(plans: Any) -> dict[str, str]:
    """The numeric literals of `plans` (the transform's and its conditions'
    plans, every plan a shown expression can come from) by the text Lean
    prints for them as doubles (`%f`, the sign apart, as `_LEAN_DOUBLE`
    reads it), each as Python's `repr` writes it: `{"3.000000": "3.0"}`.
    An integer counts as the double it is cast to (`value * 3`). A text
    that two different literals print as is left out: it doesn't say which
    it is. The map vouches for literals only: a shown expression carries
    the plans' terms, and a value the checker derives that is no literal
    keeps Lean's six decimals unless `_short_double`'s 2^33 rule applies."""
    found: dict[str, set[float]] = {}

    for x in _plan_read.objects(plans):
        if _NUMERIC.isdisjoint(x):
            continue  # most objects hold no literal: one set test, not five reads
        for k in _NUMERIC:
            if (v := _number(x.get(k))) is not None:
                found.setdefault(f"{abs(v):.6f}", set()).add(abs(v))
    return {k: repr(next(iter(v))) for k, v in found.items() if len(v) == 1}


def _short_double(m: re.Match[str], doubles: Mapping[str, str]) -> str:
    """A double literal as Python's `repr` writes it (`3.0`, `1e+302`) where
    its value is known: the one literal of the plans that Lean's text is the
    `%f` of (`plan_doubles`), or an integral one from 2^33 on, where `%f` shows any
    fraction. Any other stays as Lean wrote it: `%f` rounded it to six
    decimals, so `3.000000` may be `3.0000001`, and a shorter text would read
    as exact."""
    if (exact := doubles.get(m[1])) is not None:
        return exact
    whole, frac = m[1].split(".")
    if not frac.strip("0") and float(whole) >= _SIX_DECIMALS_EXACT:
        return repr(float(whole))
    return m[1]


def pretty(
    out: str,
    dialect: Dialect = "ibis",
    temporal: Collection[str] = (),
    doubles: Mapping[str, str] | None = None,
) -> str:
    """A named expression (`named`) with the user's operators and casts:
    `/` of integers as Ibis's `//`, `DECIMAL_10_2(TO_DECIMAL_10_2(x))` as the
    cast the user wrote, a timestamp plus microseconds as an interval
    (`temporal` names the timestamp columns), no implicit casts. `doubles`
    gives the plan's double literals exactly (`plan_doubles`)."""
    out = _drop_implicit_casts(out)
    out = _LEAN_DOUBLE.sub(lambda m: _short_double(m, doubles or {}), out)
    out = re.sub(r"(\d)d\b", r"\1", out)
    # A cast to a decimal: `DECIMAL_p_s(TO_DECIMAL_p_s(x))` (a double's), either alone.
    out = re.sub(r"\bDECIMAL_\d+_\d+\((TO_DECIMAL_\d+_\d+\([^()]*\))\)", r"\1", out)
    out = re.sub(
        r"\b(?:TO_)?DECIMAL_(\d+)_(\d+)\(([^()]*)\)",
        lambda m: _decimal(dialect, m[3], m[1], m[2]),
        out,
    )
    trunc = r"\b(?:DATE|DAY)_TRUNC_(\w+)\(([^()]*)\)"
    if dialect == "ibis":
        out = re.sub(trunc, lambda m: f"{m[2]}.truncate({m[1].lower()!r})", out)
    else:
        out = re.sub(trunc, lambda m: f"date_trunc('{m[1].lower()}', {m[2]})", _sql_avg(out))
    if temporal:
        cols = "|".join(re.escape(c) for c in sorted(temporal, key=len, reverse=True))
        out = re.sub(
            rf"(?<![\w.])({cols}) ([+-]) (-?\d+)\b",
            lambda m: f"{m[1]} {m[2]} {interval_text(int(m[3]), dialect)}",
            out,
        )
    ops = _OPS[dialect]
    pattern = "|".join(re.escape(k) for k in sorted(ops, key=len, reverse=True))
    out = re.sub(rf"(?<= )(?:{pattern})(?= )", lambda m: ops[m[0]], out)
    return _strip(_unparen(out))


#: The binding of the arithmetic operators, the same in Python and SQL.
_BINDS = {"+": 1, "-": 1, "*": 2, "/": 2, "//": 2, "%": 2}


def _unparen(s: str) -> str:
    """`s` without the parentheses arithmetic does not need: the left
    operand of an operator that binds as tightly, or an operand that binds
    tighter (`((a - b) * 100) // c` is `(a - b) * 100 // c`)."""
    p = split_bin(s)
    if p is None:
        return s
    a, op, b = _unparen(p[0]), p[1], _unparen(p[2])
    if op in _BINDS:
        if (q := split_bin(a)) and q[1] in _BINDS and _BINDS[q[1]] >= _BINDS[op]:
            a = a[1:-1]
        if (q := split_bin(b)) and q[1] in _BINDS and _BINDS[q[1]] > _BINDS[op]:
            b = b[1:-1]
    return f"({a} {op} {b})"


def interval_text(us: int, dialect: Dialect = "ibis") -> str:
    """Microseconds as the interval the user wrote: `ibis.interval(minutes=5)`,
    `INTERVAL 5 MINUTE`."""
    for name, unit in _UNITS:
        n = unit // timedelta(microseconds=1)
        if us % n == 0:
            k = us // n
            if dialect == "ibis":
                return f"ibis.interval({name}={k})"
            sql = name.upper().removesuffix("S")
            return f"INTERVAL {k} {sql}"
    return str(us)  # pragma: no cover - every count of microseconds has a unit


# -- one issue per expression the user wrote -----------------------------------


def split_bin(s: str) -> tuple[str, str, str] | None:
    """`(a op b)`, as Lean renders a binary operation, as `(a, op, b)`; None
    for anything else."""
    if not (s.startswith("(") and s.endswith(")")) or _strip(s) == s:
        return None
    inner = s[1:-1]

    def operand_end(t: str, i: int) -> int | None:
        depth, quoted = 0, False
        while i < len(t):
            c = t[i]
            if quoted:
                if c == "\\":
                    i += 1
                elif c == '"':
                    quoted = False
            elif c == '"':
                quoted = True
            elif c in "([":
                depth += 1
            elif c in ")]":
                depth -= 1
                if depth < 0:
                    return None
            elif c == " " and depth == 0:
                return i
            i += 1
        return None

    a_end = operand_end(inner, 0)
    if a_end is None:
        return None
    op_end = inner.find(" ", a_end + 1)
    if op_end < 0:
        return None
    a, op, b = inner[:a_end], inner[a_end + 1 : op_end], inner[op_end + 1 :]
    return (a, op, b) if a and op and b else None


def _minus_one(s: str) -> str | None:
    """`x` of `(x - 1)` or `(x + -1)`."""
    p = split_bin(s)
    if p and ((p[1] == "-" and p[2] == "1") or (p[1] == "+" and p[2] == "-1")):
        return p[0]
    return None


def floor_fold(s: str) -> str:
    """`s` with the portable profile's form of a floor division or modulus
    (`Expr.floorDivOf`, `floorModOf` in `core/Sverify/Core/Expr.lean`) as the
    `a / b` or `a % b` the user wrote, wherever `s` is one of its branches:
    `(((a + 1) / b) - 1)`, `((a - 1) / b)`, `((b - 1) - ((-1 - a) % b))`,
    `(((a - 1) % b) + (b + 1))`."""
    p = split_bin(s)
    if p is None:
        return s
    a, op, b = floor_fold(p[0]), p[1], floor_fold(p[2])
    if op in ("-", "+") and (x := _minus_one(s)) is not None:
        q = split_bin(x)
        if q and q[1] == "/" and (r := split_bin(q[0])) and r[1] in "+-" and r[2] == "1":
            return f"({floor_fold(r[0])} / {floor_fold(q[2])})"
    if op == "/" and (r := split_bin(a)) and r[1] in ("+", "-") and r[2] == "1":
        return f"({r[0]} / {b})"
    if op == "-" and (r := split_bin(b)) and r[1] == "%":
        dividend = split_bin(r[0])
        if dividend and dividend[:2] == ("-1", "-") and a == f"({r[2]} - 1)":
            return f"({dividend[2]} % {r[2]})"
    if op == "+" and (r := split_bin(a)) and r[1] == "%" and b == f"({r[2]} + 1)":
        dividend = split_bin(r[0])
        if dividend and dividend[1:] == ("-", "1"):
            return f"({dividend[0]} % {r[2]})"
    return f"({a} {op} {b})"


def fold(exprs: Sequence[str], floor: bool) -> list[str]:
    """For each expression (of one kind of issue), the expression it is
    reported under: the largest of `exprs` that contains it, after
    `floor_fold` where the plan divides with `division_type` FLOOR. The
    sub-expressions of one expression the user wrote, and the branches of
    the portable profile's form of a floor division, become one."""
    shown = [floor_fold(e) if floor else e for e in exprs]
    out = []
    for e, f in zip(exprs, shown, strict=True):
        best = max(
            (j for j, (g, h) in enumerate(zip(exprs, shown, strict=True)) if e in g or f in h),
            key=lambda j: (len(exprs[j]), -j),
        )
        out.append(shown[best])
    return out


# -- conditions as the user wrote them -----------------------------------------

_UNITS = (
    ("weeks", timedelta(weeks=1)),
    ("days", timedelta(days=1)),
    ("hours", timedelta(hours=1)),
    ("minutes", timedelta(minutes=1)),
    ("seconds", timedelta(seconds=1)),
    ("milliseconds", timedelta(milliseconds=1)),
    ("microseconds", timedelta(microseconds=1)),
)

_IBIS_UNITS = {
    "YEAR": "years",
    "QUARTER": "quarters",
    "MONTH": "months",
    "WEEK": "weeks",
    "DAY": "days",
    "HOUR": "hours",
    "MINUTE": "minutes",
    "SECOND": "seconds",
    "MILLISECOND": "milliseconds",
    "MICROSECOND": "microseconds",
    "NANOSECOND": "nanoseconds",
}


def value_text(v: Any) -> str:
    """A Python value as the user would write it: `datetime(9999, 1, 1)`,
    `date(2024, 1, 31)`, `timedelta(minutes=5)`, `ibis.interval(minutes=5)`."""
    if isinstance(v, datetime):
        parts = [v.year, v.month, v.day, v.hour, v.minute, v.second, v.microsecond]
        while len(parts) > 3 and parts[-1] == 0:
            parts.pop()
        return f"datetime({', '.join(map(str, parts))})"
    if isinstance(v, date):
        return f"date({v.year}, {v.month}, {v.day})"
    if isinstance(v, timedelta):
        if not v:
            return "timedelta(0)"
        for name, unit in _UNITS:
            if v % unit == timedelta(0):
                return f"timedelta({name}={v // unit})"
    import ibis.expr.operations as ops
    import ibis.expr.types as ir

    if isinstance(v, ir.Expr) and isinstance(op := v.op(), ops.Literal):
        if op.dtype.is_interval():
            unit = _IBIS_UNITS.get(op.dtype.unit.name, op.dtype.unit.name.lower())
            return f"ibis.interval({unit}={op.value})"
        return value_text(op.value)
    if hasattr(v, "__deferred_repr__"):
        return v.__deferred_repr__()
    return getattr(v, "__name__", None) or repr(v)


def deferred_text(d: Any) -> str:
    """An Ibis deferred condition (`_.ts < datetime(9999, 1, 1)`) as written,
    with its values in Python's short forms (`value_text`) where Ibis's own
    repr shows `datetime.datetime(9999, 1, 1, 0, 0)` or
    `<scalar[interval('m')]>`."""
    from ibis.common import deferred as dd

    def go(r: Any) -> str:
        if isinstance(r, dd.Deferred):
            return go(r._resolver)
        if isinstance(r, dd.Just | dd.JustUnhashable):
            return value_text(getattr(r, "value", None))
        if isinstance(r, dd.Attr) and isinstance(r.name, dd.Just):
            return f"{go(r.obj)}.{r.name.value}"
        if isinstance(r, dd.Item) and isinstance(r.indexer, dd.Just):
            return f"{go(r.obj)}[{r.indexer.value!r}]"
        if isinstance(r, dd.Call):
            args = [go(a) for a in r.args] + [f"{k}={go(v)}" for k, v in r.kwargs.items()]
            return f"{go(r.func)}({', '.join(args)})"
        if isinstance(r, dd.UnaryOperator):
            return f"{dd._operator_symbols[r.func]}{go(r.arg)}"
        if isinstance(r, dd.BinaryOperator):
            return f"({go(r.left)} {dd._operator_symbols[r.func]} {go(r.right)})"
        if isinstance(r, dd.Sequence):
            elems = ", ".join(go(v) for v in getattr(r, "values", ()))
            return f"({elems})" if getattr(r, "typ", list) is tuple else f"[{elems}]"
        return repr(r)

    try:
        return go(d)
    except Exception:  # noqa: BLE001 - a label falls back to Ibis's repr
        return repr(d)


_PLAIN_OPS = {"==": "=", "!=": "≠", ">=": "≥", "<=": "≤"}


def plain(label: str) -> str:
    """A condition's label in words: `(_.amount > 10)` is "amount > 10",
    `_.id.notnull()` "id is never NULL", `unique(id)` "no two rows share
    id", `max_rows(10)` "at most 10 rows"."""
    s = label.strip()
    while s.startswith("(") and s.endswith(")") and _balanced(s[1:-1]):
        s = s[1:-1].strip()
    if m := re.fullmatch(r"unique\((.*)\)", s):
        cols = m.group(1)
        return f"no two rows share {cols}" if "," not in cols else f"no two rows share ({cols})"
    if m := re.fullmatch(r"max_rows\((\d+)\)", s):
        return f"at most {int(m.group(1)):,} rows"
    if m := re.fullmatch(r"rows_per\(\[(.*)\], at_most=(\d+)\)", s):
        return f"at most {m.group(2)} rows per {m.group(1)}"
    if m := re.fullmatch(r"references\((\w+), (\w+)\.(\w+)\)", s):
        return f"every {m.group(1)} is a {m.group(3)} of {m.group(2)}"
    if m := re.fullmatch(r"arrives_within\((\w+), (.*)\)", s):
        return f"rows arrive at most {m.group(2)} late by {m.group(1)}"
    s = re.sub(r"_\.(\w+)\.notnull\(\)", r"\1 is never NULL", s)
    s = re.sub(r"_\.(\w+)\.isnull\(\)", r"\1 is NULL", s)
    s = re.sub(r"\b_\.", "", s)
    for op, word in _PLAIN_OPS.items():
        s = s.replace(f" {op} ", f" {word} ")
    return s.replace(" & ", " and ").replace(" | ", " or ")


def _balanced(s: str) -> bool:
    depth = 0
    for ch in s:
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth < 0:
            return False
    return depth == 0


def _opened(plan: Mapping[str, Any] | None, boxes: Iterable[str]) -> list[tuple[str, bool]]:
    """The plan's open measures, once each, as `(quantile_cont(x), False)`;
    a black box in `boxes` is marked True."""
    opened: list[tuple[str, bool]] = []
    if plan is not None:
        columns(plan, opened, frozenset(boxes))
    return list(dict.fromkeys(opened))


def no_facts(plan: Mapping[str, Any] | None, boxes: Iterable[str] = ()) -> str:
    """Why a report keeps no column facts where the plan has an open measure
    (ruling 383): the analysis covers one order of the rows."""
    names = ", ".join(f"`{n}`" for n, _ in _opened(plan, boxes)) or "an aggregate"
    return (
        f"no column facts: the plan has an open measure ({names}), "
        "and the analysis covers one order"
    )


def open_measures(plan: Mapping[str, Any] | None, boxes: Iterable[str] = ()) -> str:
    """Why a postcondition's proof does not cover the plan's open measures,
    in words, one clause per measure (ruling 377): a quantile may give
    another double between the two neighbours, and a black box in `boxes`
    may receive its rows in another order; the proof covers one of each."""
    clauses = [
        f"`{n}` (a black box) may receive its rows in another order, and the proof covers one order"
        if box
        else f"`{n}` may give another double between the two neighbours, and the proof covers one"
        for n, box in _opened(plan, boxes)
    ]
    return "; ".join(clauses) or "an aggregate's result is open, and the proof covers one value"


def own_order(engine: str, where: str) -> str:
    """Why nothing is proved under `engine`'s own semantics of a plan that orders values at the
    options `where`: the plan computes the portable order (ruling 575)."""
    return (
        f"{engine} orders values in its own way at {where}, and the plan gives the portable "
        'order: verify with semantics="portable"'
    )


def profile_options(engine: str, opened: Sequence[str], pinned: Sequence[str]) -> str:
    """Why a condition the portable semantics proves is not proved under
    `engine`'s own profile (`Postcondition.why` for `profile_open`), from the
    options the plan reads with no basis: those `engine` pins to a value other
    than the portable profile's, which the proof does not cover yet, and those it
    leaves open (#3175)."""
    parts = []
    if pinned:
        parts.append(f"sets {', '.join(pinned)} differently, which the proof does not cover yet")
    if opened or not pinned:
        parts.append(f"may compute other values at {', '.join(opened) or 'an option'}")
    return f"it holds in sverify's portable semantics, and {engine} " + ", and ".join(parts)
