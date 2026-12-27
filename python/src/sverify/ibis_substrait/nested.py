"""Nested-value rules of the Ibis producer: lists, structs, lambdas and UNNEST.

Part of the Ibis producer (`sverify.ibis_substrait`), derived from
ibis-substrait (Apache License 2.0); `__init__.py` notes the changes.
"""

from __future__ import annotations

import ctypes
from collections.abc import Callable
from typing import Any

import ibis.expr.datatypes as dt
import ibis.expr.operations as ops

from sverify.ibis_substrait._base import (
    CONSTANT_FIX,
    Exprs,
    _common,
    _is_single,
    _unary,
    exact,
    refuse_nested,
    register,
    register_rels,
    rel,
    same_type,
)
from sverify.ibis_substrait._constructs import op_construct
from sverify.plan_json import (
    Json,
    ProducerUnsupported,
    Unsupported,
    call,
    cast_json,
    chain,
    field_ref,
    float_common,
    if_then,
    literal,
    type_json,
)


def reference(segment: Json, expr: Json) -> Json:
    """A reference with `segment` into the value of `expr` (#94)."""
    return {"selection": {"directReference": segment, "expression": expr}}


#: The parameter of the innermost lambda.
PARAM = {
    "selection": {"directReference": {"structField": {"field": 0}}, "lambdaParameterReference": {}}
}


class _Body(Exprs):
    """A lambda's body. The model's lambdas are closed (#94): the body reads
    its parameter and constants, not the table's columns or an outer lambda's
    parameter."""

    def __init__(self, param: Any):
        super().__init__({})
        self.param = param

    def translate(self, op: Any) -> Json:
        if isinstance(op, ops.Argument):
            if op != self.param:
                raise Unsupported(
                    "a lambda body that reads an outer lambda's parameter is not supported "
                    "yet (#327)",
                    construct="LAMBDA",
                )
            return PARAM
        if isinstance(op, ops.Field):
            raise Unsupported(
                "a lambda body that reads the table's columns is not supported yet (#327)",
                construct="LAMBDA",
            )
        return super().translate(op)


def lambda_json(param_type: Any, body: Json) -> Json:
    """A lambda of one parameter of type `param_type`."""
    params = {"types": [type_json(param_type)], "nullability": "NULLABILITY_REQUIRED"}
    return {"lambda": {"parameters": params, "body": body}}


def _higher_order(name: str) -> Callable[[Exprs, Any], Json]:
    """`array.map(f)` and `array.filter(f)`: `transform` and `filter` with
    `f` as a lambda (#94)."""

    def rule(x: Exprs, op: Any) -> Json:
        if op.index is not None:
            raise Unsupported(
                "lambdas that take the element's index are not supported yet (#327)",
                construct="LAMBDA",
            )
        refuse_nested(op, op.body)
        body = _Body(op.param)(op.body, op.body.dtype if op.body.dtype.is_floating() else None)
        return call(name, [x(op.arg), lambda_json(op.arg.dtype.value_type, body)])

    return rule


def _array_contains(x: Exprs, op: Any) -> Json:
    # Ibis's `contains` is true where an element IS NOT DISTINCT FROM the
    # value, as Polars has it: `any_match` with that predicate (#94). The
    # lambda is closed, so the value is a constant.
    if not isinstance(op.other, ops.Literal):
        raise ProducerUnsupported(
            "contains needs a constant value (a lambda reading a column is not supported yet)",
            CONSTANT_FIX,
            construct="function contains",
        )
    if op.other.value is None:
        # DuckDB's `list_contains` of NULL is NULL for a non-empty list (#4352,
        # M22, duckdb-list-contains-null).
        raise ProducerUnsupported(
            "contains(NULL) is not supported: Ibis on DuckDB gives NULL for a non-empty "
            "array, not whether it holds a NULL element",
            construct="function contains",
        )
    elem = op.arg.dtype.value_type
    # DuckDB compares the elements of a FLOAT[] with `0.1` at FLOAT (#5483).
    t = float_common([elem, exact(op.other)]) or _common(elem, op.other.dtype)
    param = PARAM if same_type(elem, t) or elem.is_null() else cast_json(PARAM, t)
    body = call("is_not_distinct_from", [param, x(op.other, t)])
    return call("any_match", [x(op.arg), lambda_json(elem, body)])


def _struct_field(x: Exprs, op: Any) -> Json:
    # A struct is positional in the model: the field by its ordinal.
    i = list(op.arg.dtype.names).index(op.field)
    return reference({"structField": {"field": i}}, x(op.arg))


def _array_index(x: Exprs, op: Any) -> Json:
    # Ibis's `a[i]` is zero-based, negative from the end and NULL out of
    # range, as Substrait's `ListElement` is; its offset is a constant.
    if not isinstance(op.index, ops.Literal) or op.index.value is None:
        raise Unsupported("a list element needs a constant index", construct="LIST INDEX")
    return reference({"listElement": {"offset": int(op.index.value)}}, x(op.arg))


def _table_unnest(op: Any) -> Json:
    # No standard Substrait relation: an `ExtensionSingleRel` with our own
    # detail (`docs/nested-values.md`). The column keeps its place.
    if op.offset is not None:
        raise ProducerUnsupported("unnest(offset=) is not supported", construct="function unnest")
    if op.column_name != op.column.name or not isinstance(op.column, ops.Field):
        raise ProducerUnsupported(
            "unnest must unnest a column in place", construct="function unnest"
        )
    col = list(op.parent.schema.names).index(op.column.name)
    source = rel(op.parent)
    if op.keep_empty:
        source = _keep_empty(source, op.parent.schema, col)
    detail = {"@type": "type.googleapis.com/sverify.Unnest", "column": col}
    return {"extensionSingle": {"input": source, "detail": detail}}


def _keep_empty(source: Json, schema: Any, col: int) -> Json:
    """`unnest(keep_empty=True)` (#1917, ruling 181): an empty or NULL list is
    `[NULL]` first, so that the one row Rel.unnest gives it keeps the other
    columns and has a NULL element. A project, not a union with the empty
    rows: the input is read once."""
    lst = field_ref(col)
    empty = call("or", [call("is_null", [lst]), call("equal", [call("cardinality", [lst]),
                                                              literal(0, dt.int64)])])  # fmt: skip
    one_null = literal([None], schema.types[col])
    fixed = if_then([(empty, one_null)], lst)
    n = len(schema)
    mapping = [n if i == col else i for i in range(n)]
    return {
        "project": {
            "common": {"emit": {"outputMapping": mapping}},
            "input": source,
            "expressions": [fixed],
        }
    }


def _elements(x: Exprs, op: Any, elem: Any) -> Json:
    """The list `op` with its elements at the type `elem`. The model casts no
    list: a constant is written at that type, and integers of another width
    are the same values, which DuckDB widens itself."""
    if op.dtype.is_null():
        return literal(None, dt.Array(value_type=elem))
    if isinstance(op, ops.Literal):
        return x(ops.Literal(op.value, dt.Array(value_type=elem)))
    own = op.dtype.value_type
    if not (same_type(own, elem) or (own.is_integer() and elem.is_integer())):
        raise ProducerUnsupported(
            f"a list of {own} where one of {elem} is needed is not supported",
            f"store the list with elements of type {elem}",
            construct="CAST",
            issue=348,
        )
    return x(op)


def _array_concat(x: Exprs, op: Any) -> Json:
    """`a.concat(b, …)`: Ibis's is NULL where a list is, and `list_concat`
    reads a NULL list as empty."""
    if op.dtype.value_type.is_decimal():
        raise ProducerUnsupported(
            "concat of lists of decimals is not supported",
            "store the lists with float64 elements",
            construct="function list_concat",
            issue=348,
        )
    lists = [_elements(x, a, op.dtype.value_type) for a in op.arg]
    nulls = [
        call("is_null", [e])
        for a, e in zip(op.arg, lists, strict=True)
        if not isinstance(a, ops.Literal) or a.value is None
    ]
    joined = chain("list_concat", lists)
    if not nulls:
        return joined
    return if_then([(chain("or", nulls), literal(None, op.dtype))], joined)


def _array_position(x: Exprs, op: Any) -> Json:
    """`a.index(v)` from 0: -1 where no element is `v`, NULL where the list or
    `v` is. `list_position` counts from 1 and finds a NULL."""
    elem = _common(op.arg.dtype.value_type, op.other.dtype)
    if elem.is_floating() or elem.is_nested() or elem.is_decimal():
        # As in SQL: DuckDB has `-0.0 = 0.0` and NaN = NaN there.
        raise ProducerUnsupported(
            f"index() compares {elem} values here, which is not supported",
            "store the list with integer or string elements, and look for one of those",
            construct="function list_position",
            issue=348,
        )
    lst, value = _elements(x, op.arg, elem), x(op.other, elem)
    found = cast_json(call("list_position", [lst, value]), dt.int64)
    # A position is at most the list's length: where nothing bounds that, the subtraction is
    # unproved, for an overflow that can't happen (#5484).
    at = call("subtract", [call("coalesce", [found, literal(0, dt.int64)]), literal(1, dt.int64)])
    null = call("or", [call("is_null", [lst]), call("is_null", [value])])
    return if_then([(null, literal(None, dt.int64))], at)


def _holds_single(op: Any) -> bool:
    """Whether `op` is a NULL, or a constant that a FLOAT holds exactly."""
    if not isinstance(op, ops.Literal):
        return bool(op.dtype.is_null())
    return op.value is None or ctypes.c_float(op.value).value == op.value


def _array(x: Exprs, op: Any) -> Json:
    """`[a, b]` as `list_prepend(a, list_prepend(b, []))`, the elements of a
    list that are not constants (#1910)."""
    refuse_nested(op, *op.exprs)
    if op.dtype.value_type.is_float64() and _is_single(*op.exprs):
        # DuckDB rounds each element to a FLOAT first, and Ibis casts that list to DOUBLE[].
        for e in op.exprs:
            if not exact(e).is_float32() and not _holds_single(e):
                raise ProducerUnsupported(
                    "a list of a float32 column and a number that DuckDB rounds to FLOAT (fp32) "
                    "is not supported",
                    'cast the float32 column with .cast("float64")',
                    construct=op_construct(op),
                    issue=417,
                )
    out = literal([], op.dtype)
    for e in reversed(op.exprs):
        out = call("list_prepend", [x(e, op.dtype.value_type), out])
    return out


register(
    {
        ops.Array: _array,
        ops.StructField: _struct_field,
        ops.ArrayIndex: _array_index,
        ops.ArrayLength: _unary("cardinality"),
        ops.ArrayContains: _array_contains,
        ops.ArrayConcat: _array_concat,
        ops.ArrayPosition: _array_position,
        ops.ArrayFlatten: _unary("flatten"),
        ops.ArrayMap: _higher_order("transform"),
        ops.ArrayFilter: _higher_order("filter"),
    }
)


register_rels(
    {
        ops.TableUnnest: _table_unnest,
    }
)
