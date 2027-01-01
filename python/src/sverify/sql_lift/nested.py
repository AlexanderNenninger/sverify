"""The lift's rules of lists: list literals and indexing."""

from __future__ import annotations

import json
from typing import Any

import ibis.expr.datatypes as dt
import sqlglot.expressions as sge

from sverify._dialect import difference
from sverify.plan_json import SqlUnsupported, Unsupported, literal
from sverify.plan_json import same_type as _same
from sverify.sql_lift._base import _Lift
from sverify.sql_lift.surface import _KNOWN, _category, _shown, transform_up
from sverify.sql_lift.toolkit import PARSE_REWRITES, Column, E, Sub, fn, register


def _array(lf: _Lift, node: sge.Array, sub: Sub, scope: list[Column]) -> E:
    """A list `[a, b, …]` (#348) at its elements' common type as DuckDB types
    it (`[1, 2.5]` is a `DECIMAL(11,1)[]`): a literal of constants, else
    (#812) `list_prepend(a, list_prepend(b, []))`."""
    es = [sub(e) for e in node.expressions]
    if not es:
        raise SqlUnsupported(
            "an empty list literal is not supported yet, with or without a cast",
            issue=348,
            construct="LIST LITERAL",
        )
    t = lf.common(es, "a list literal")
    if t.is_decimal():
        # The model holds a decimal unscaled; inside a list nothing rescales it.
        raise Unsupported(
            f"a list of {t} is not supported yet; cast the elements to DOUBLE",
            construct="LIST LITERAL",
        )
    lt = dt.Array(value_type=t)
    if all(e.constant for e in es):
        values = [lf.to(e, t).value for e in es]
        return E(literal(values, lt), lt, values)
    if t.is_floating() and not any("selection" in json.dumps(e.json) for e in es):
        # Lean reads a double constant as its code, of no kind of its own: the
        # list's elements would be integers to it (`Expr.kind`), as a cast
        # `'nan'::DOUBLE` the lift does not fold is (`types/float/nested_nan`).
        raise Unsupported(
            f"{_shown(node)}: a list of DOUBLE constants that are not literals is not "
            "supported yet; write them as numbers",
            construct="LIST LITERAL",
        )
    out = literal([], lt)
    for e in reversed(es):
        out = fn("list_prepend", [lf.to(e, t).json, out], lt)
    return E(out, lt)


def _list(lf: _Lift, x: E, what: str) -> Any:
    """The list type of `x`, which `what` needs."""
    if not x.type.is_array():
        raise SqlUnsupported(
            f"{what} of a {x.type} is not supported", issue=348, construct=f"function {what}"
        )
    return x.type


def _len(lf: _Lift, node: sge.ArraySize, sub: Sub, scope: list[Column]) -> E:
    """`len(l)`, `array_length(l)`: the number of elements, NULL ones
    included (`UnFn.cardinality`, #812)."""
    if node.expression is not None:
        raise SqlUnsupported(
            f"{_shown(node)}: array_length of a dimension is not supported",
            issue=348,
            construct="function array_length",
        )
    x = sub(node.this)
    _list(lf, x, "array_length")
    return E(fn("cardinality", [x.json], dt.int64), dt.int64)


def _needle(lf: _Lift, node: sge.Expression, lst: E, x: E, name: str) -> tuple[E, Any]:
    """The value looked for in a list, at the list's element type. Doubles
    and nested values compare otherwise in DuckDB (`-0.0 = 0.0`, NaN = NaN),
    so they are refused."""
    elem = _list(lf, lst, name).value_type
    if elem.is_floating() or elem.is_nested() or elem.is_decimal():
        raise SqlUnsupported(
            f"{_shown(node)}: {name} of a list of {elem} is not supported yet",
            issue=348,
            construct=f"function {name}",
        )
    if x.type.is_null():
        return E(literal(None, elem), elem, None), elem
    t = lf.common([E(lst.json, elem), x], name)
    if not _same(t, elem):
        raise SqlUnsupported(
            f"{_shown(node)}: {name} of a {x.type} in a list of {elem}",
            issue=348,
            construct=f"function {name}",
        )
    return lf.to(x, elem), elem


def _contains(lf: _Lift, node: sge.ArrayContains, sub: Sub, scope: list[Column]) -> E:
    """`list_contains(l, x)` (`list_has`, `array_contains`): whether an
    element equals `x`; NULL for a NULL list or `x` (`BinFn.listContains`,
    #812)."""
    lst = sub(node.this)
    x, _ = _needle(lf, node, lst, sub(node.expression), "list_contains")
    # DuckDB 2.0.1 reads `list_contains([], NULL)` natively as FALSE, where the plan and 2.0.0
    # give NULL: a listed exception under every semantics, unless the needle is a literal
    # (D54, ruling 208).
    if not isinstance(node.expression, sge.Literal):
        lf.differences.append(
            difference("list_contains_null_needle", _category(node), _shown(node))
        )
    return E(fn("list_contains", [lst.json, x.json], dt.boolean), dt.boolean)


def _concat(lf: _Lift, node: sge.ArrayConcat, sub: Sub, scope: list[Column]) -> E:
    """`list_concat(l, m, …)` (`array_cat`, `||` of lists): a NULL list is
    empty (`BinFn.listConcat`, #812)."""
    es = [sub(e) for e in [node.this, *node.expressions]]
    for e in es:
        if not (e.type.is_array() or e.type.is_null()):
            raise SqlUnsupported(
                f"{_shown(node)}: list_concat of a {e.type} is not supported",
                issue=348,
                construct="function list_concat",
            )
    lists = [e for e in es if e.type.is_array()]
    if not lists:
        raise Unsupported(
            f"{_shown(node)} of NULLs has no element type; cast them",
            construct="function list_concat",
        )
    t = lf.common([E(e.json, e.type.value_type) for e in lists], "list_concat")
    if t.is_decimal():
        raise Unsupported(
            f"a list of {t} is not supported yet; cast the elements to DOUBLE",
            construct="function list_concat",
        )
    lt = dt.Array(value_type=t)
    out = lf.to(es[0], lt).json if es[0].type.is_array() else literal(None, lt)
    for e in es[1:]:
        right = lf.to(e, lt).json if e.type.is_array() else literal(None, lt)
        out = fn("list_concat", [out, right], lt)
    return E(out, lt)


def _push(lf: _Lift, node: sge.ArrayAppend | sge.ArrayPrepend, sub: Sub, scope: list[Column]) -> E:
    """`list_append(l, x)` and `list_prepend(x, l)` (`array_append`, …): `l`
    with `x` at the end (front); a NULL `l` is empty and a NULL `x` an
    element, as `list_concat` of `l` and `[x]` (#327)."""
    one = sge.Array(expressions=[node.expression])
    parts = [node.this, one] if isinstance(node, sge.ArrayAppend) else [one, node.this]
    return _concat(lf, sge.ArrayConcat(this=parts[0], expressions=[parts[1]]), sub, scope)


def _flatten(lf: _Lift, node: sge.Flatten, sub: Sub, scope: list[Column]) -> E:
    """`flatten(l)`: the lists of a list of lists in a row, a NULL inner list
    left out (`BinFn.flatten`, #327)."""
    x = sub(node.this)
    if not (x.type.is_array() and x.type.value_type.is_array()):
        raise SqlUnsupported(
            f"flatten of a {x.type} is not supported", issue=327, construct="function flatten"
        )
    return E(fn("flatten", [x.json], x.type.value_type), x.type.value_type)


def _position(lf: _Lift, node: sge.ArrayPosition, sub: Sub, scope: list[Column]) -> E:
    """`list_position(l, x)` (`list_indexof`, `array_position`): the
    position from 1 of the first element equal to `x`, a NULL `x` finding a
    NULL element; NULL when none is (`BinFn.listPosition`, #812). DuckDB
    types it an INTEGER."""
    lst = sub(node.this)
    x, _ = _needle(lf, node, lst, sub(node.expression), "list_position")
    return E(fn("list_position", [lst.json, x.json], dt.int32), dt.int32)


def _bracket(lf: _Lift, node: sge.Bracket, sub: Sub, scope: list[Column]) -> E:
    """`l[i]` of a list (#348): DuckDB counts from 1, and from the end for a
    negative `i`; `l[0]` and an index out of range are NULL. SQLGlot has
    already subtracted 1 from a constant index (`l[-1]` reads as -2), which is
    added back here. Slices are not supported yet."""
    x = sub(node.this)
    if not x.type.is_array():
        raise SqlUnsupported(
            f"{_shown_index(node)}: indexing a {x.type} is not supported yet",
            issue=348,
            construct="LIST INDEX",
        )
    if len(node.expressions) != 1 or isinstance(node.expressions[0], sge.Slice):
        raise SqlUnsupported(
            f"{_shown(node)}: list slices are not supported yet", issue=348, construct="LIST SLICE"
        )
    k = sub(node.expressions[0])
    if not (k.constant and isinstance(k.value, int) and not isinstance(k.value, bool)):
        raise Unsupported(
            f"{_shown_index(node)}: a list element needs a constant index", construct="LIST INDEX"
        )
    d = k.value + 1
    elem = x.type.value_type
    if d == 0:
        return E(literal(None, elem), elem, None)
    offset = d - 1 if d > 0 else d
    ref = {
        "selection": {"directReference": {"listElement": {"offset": offset}}, "expression": x.json}
    }
    return E(ref, elem)


def _shown_index(node: sge.Bracket) -> str:
    """`l[k]` as the query wrote it: SQLGlot reads a typed index `k` as
    `k + -1` (SG-16), as `_index` writes one, and prints it back as `k + 0` or
    `k + -1` (#4351). An `offset` of 1 prints `k` unchanged."""
    k = node.expressions[0] if len(node.expressions) == 1 else None
    if not (
        isinstance(k, sge.Add)
        and isinstance(k.expression, sge.Neg)
        and k.expression.this == sge.Literal.number(1)
    ):
        return _shown(node)
    return _shown(sge.Bracket(this=node.this.copy(), expressions=[k.this.copy()], offset=1))


def _index(k: sge.Expr) -> sge.Expr:
    """An index as SQLGlot reads one inside brackets: less 1 (SG-16), folded
    for a constant, also in parentheses (#4351, L15), and `k + -1` otherwise,
    which `_bracket` adds 1 back to. Kept unchanged,
    `list_extract(l, CAST(1 AS INT))` read the second element (#4598)."""
    k = k.unnest()  # `(1)`
    if isinstance(k, sge.Literal) and not k.is_string and k.this.lstrip("-").isdigit():
        return sge.Literal.number(int(k.this) - 1)
    if isinstance(k, sge.Neg) and isinstance(k.this, sge.Literal) and k.this.this.isdigit():
        return sge.Literal.number(-int(k.this.this) - 1)
    return sge.Add(this=k, expression=sge.Neg(this=sge.Literal.number(1)))


def _rewrite(tree: sge.Expr) -> sge.Expr:
    """DuckDB's other names of indexing and of list literals (#327):
    `list_extract(l, i)`, `list_element` and `array_extract` are `l[i]`, and
    `array_value(a, …)` is `[a, …]`."""

    def node(n: sge.Expr) -> sge.Expr:
        if type(n) is not sge.Anonymous:
            return n
        name = n.name.lower()
        if name in ("list_extract", "list_element", "array_extract") and len(n.expressions) == 2:
            lst, k = n.expressions
            return sge.Bracket(this=lst, expressions=[_index(k)])
        if name in ("list_position", "list_indexof", "array_indexof"):
            if len(n.expressions) != 2:
                raise SqlUnsupported(
                    f"{_shown(n)} takes a list and a value",
                    hint="call it with a list and a value",
                    construct=f"function {name}",
                )
            lst, x = n.expressions
            return sge.ArrayPosition(this=lst, expression=x)
        if name in ("list_first", "list_last") and len(n.expressions) == 1:
            # `l[1]` and `l[-1]`: NULL for an empty or NULL list.
            lst = n.expressions[0]
            k = (
                sge.Literal.number(1)
                if name == "list_first"
                else sge.Neg(this=sge.Literal.number(1))
            )
            return sge.Bracket(this=lst, expressions=[_index(k)])
        if name == "array_value":
            if any(e.meta.get("array_value") for e in n.expressions):
                # Fixed-size arrays, which raise where their sizes differ; the
                # model's lists do not.
                raise Unsupported(
                    "array_value of arrays is not supported: DuckDB's fixed-size arrays must "
                    "agree in size, which the model's lists do not (#327)",
                    issue=327,
                    construct="function array_value",
                )
            out = sge.Array(expressions=list(n.expressions))
            out.meta["array_value"] = True  # a fixed-size array, for the check above
            return out
        return n

    return transform_up(tree, node)


_KNOWN.update(
    {"list_extract", "list_element", "array_extract", "array_value", "list_first", "list_last"}
)
PARSE_REWRITES.append((_rewrite, (sge.Anonymous,)))

register(
    {
        sge.Array: _array,
        sge.Bracket: _bracket,
        sge.ArraySize: _len,
        sge.ArrayContains: _contains,
        sge.ArrayConcat: _concat,
        sge.ArrayAppend: _push,
        sge.ArrayPrepend: _push,
        sge.Flatten: _flatten,
        sge.ArrayPosition: _position,
    }
)
