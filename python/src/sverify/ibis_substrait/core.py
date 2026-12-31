"""Core rules of the Ibis producer: columns, constants, arithmetic,
comparisons, logic, conditionals, NULL handling, math and bitwise operations.

Part of the Ibis producer (`sverify.ibis_substrait`), derived from
ibis-substrait (Apache License 2.0); `__init__.py` notes the changes.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import ibis.expr.datatypes as dt
import ibis.expr.operations as ops
import ibis.expr.rules as rlz

from sverify.ibis_substrait._base import (
    FLOAT_FIX,
    AsFloat,
    AsIbis,
    Declared,
    Exprs,
    _common,
    _common_exact,
    _decimal,
    _decimal_args,
    _digits,
    _is_single,
    _unary,
    _undeclared,
    cast_text,
    exact,
    register,
    register_refusals,
    same_type,
    single_fix,
    table_rules,
)
from sverify.ibis_substrait._constructs import op_construct, op_label
from sverify.plan_json import (
    Json,
    ProducerUnsupported,
    Unsupported,
    between,
    call,
    cast_json,
    field_ref,
    floor_call,
    ieee_divide,
    if_then,
    in_values,
    literal,
    logical,
    semantics,
    type_json,
)

_NONDETERMINISTIC = "each run gives another value, so no contract can be proved about it"


def _field(x: Exprs, op: Any) -> Json:
    if op.rel not in x.offsets:
        raise ProducerUnsupported(
            f"column {op.name} refers to a relation outside its input "
            "(a correlated subquery is supported in EXISTS, and as a scalar subquery of "
            "aggregates filtered by equalities with the outer table)",
            construct="SUBQUERY",
        )
    return field_ref(x.offsets[op.rel] + op.rel.schema.names.index(op.name))


def _literal(x: Exprs, op: Any) -> Json:
    if op.dtype.is_floating() and (t := exact(op)).is_decimal():
        return literal(repr(op.value), t)  # as Ibis writes it: `0.1`
    return literal(op.value, exact(op) if op.dtype.is_floating() else op.dtype)


def _logical(name: str, kind: type) -> Callable[[Exprs, Any], Json]:
    """`AND` or `OR`: a chain `a & b & c` is one call, whose operands the
    checker evaluates in order (`plan_json.logical`)."""

    def go(x: Exprs, op: Any) -> Json:
        operands = [op.right]
        while isinstance(op.left, kind):
            op = op.left
            operands.append(op.right)
        return logical(name, [x(o) for o in [op.left, *reversed(operands)]])

    return go


def _arith(name: str) -> Callable[[Exprs, Any], Json]:
    """Ibis computes in the operation's type: cast the operands to it. The
    model computes decimals at their exact scales itself."""

    def rule(x: Exprs, op: Any) -> Json:
        _refuse_single(op)
        if exact(op).is_decimal():
            return call(name, [x(op.left), x(op.right)])
        return call(name, [x(op.left, exact(op)), x(op.right, exact(op))])

    return rule


def _refuse_single(op: Any) -> None:
    """Refuse arithmetic that DuckDB rounds to a float32 (#417), and what only
    Ibis calls one: beside a float32 constant DuckDB computes in DECIMAL or
    DOUBLE, so `i % ibis.literal(0.1, "float32")` is 0 there and 0.1 in double."""
    if op.dtype.is_float32() and not _is_single(op.left, op.right):
        text = cast_text(op)
        raise ProducerUnsupported(
            f"{op_label(type(op).__name__)} with a float32 constant, which Ibis types float32 and "
            "DuckDB computes as a DECIMAL or a DOUBLE, is not supported",
            f"write `{text}`"
            if text is not None
            else "write the constant as a Python float, and cast a float32 column with "
            '.cast("float64")',
            construct=op_construct(op),
            issue=417,
        )
    if _is_single(op.left, op.right):
        raise ProducerUnsupported(
            f"{op_label(type(op).__name__)} of a float32, which DuckDB computes at FLOAT (fp32), "
            "is not supported",
            single_fix(op),
            construct=op_construct(op),
            issue=417,
        )


def _floors() -> bool:
    """Does the profile the plan is produced for floor integer `//` and `%`
    (`Profile.floor_division`, Polars's)? Then the producer writes them
    as that engine computes them."""
    from sverify import _plugins

    p = _plugins.need(semantics())
    return p is not None and p.profile is not None and p.profile.floor_division


def _modulus(x: Exprs, op: Any) -> Json:
    """`%`; of doubles, sverify's own `sverify_fmod` (C's `fmod`, #256), as
    Substrait's `modulus` has no double impl."""
    _refuse_single(op)
    if exact(op).is_floating():
        args = [x(op.left, exact(op)), x(op.right, exact(op))]
        if _floors():
            # The engine's `%` floors the quotient (Polars's, `Profile.polars`).
            return floor_call("sverify_fmod", args)
        return call("sverify_fmod", args)
    if _floors() and exact(op).is_integer():
        # The engine's `%` takes the divisor's sign (Polars's, `Profile.polars`).
        return floor_call("modulus", [x(op.left, exact(op)), x(op.right, exact(op))])
    if _floors() and exact(op).is_decimal():
        # So does its `%` of decimals (polars-decimal-modulus, D62).
        return floor_call("modulus", [x(op.left), x(op.right)])
    return _arith("modulus")(x, op)


def _compare(name: str) -> Callable[[Exprs, Any], Json]:
    def rule(x: Exprs, op: Any) -> Json:
        if _decimal_args(op.left, op.right):
            return call(name, [x(op.left), x(op.right)])
        t = _common_exact([op.left, op.right])
        if t.is_float32() and any(
            not (exact(a).is_float32() or isinstance(a, ops.Literal)) for a in (op.left, op.right)
        ):
            raise ProducerUnsupported(
                "a float32 is compared with a number that DuckDB rounds to FLOAT (fp32) first, "
                "which is not supported",
                single_fix(op),
                construct=op_construct(op),
                issue=417,
            )
        return call(name, [x(op.left, t), x(op.right, t)])

    return rule


def _power(x: Exprs, op: Any) -> Json:
    # Ibis types integer powers as doubles, but its SQL computes `POW` in
    # integers (which fails on overflow and negative exponents) and converts
    # the result.
    if op.left.dtype.is_integer() and op.right.dtype.is_integer():
        t = _common(op.left.dtype, op.right.dtype)
        return cast_json(call("power", [x(op.left, t), x(op.right, t)]), op.dtype)
    return call("power", [x(op.left, op.dtype), x(op.right, op.dtype)])


def _divide(x: Exprs, op: Any) -> Json:
    # Ibis's `/` is division of doubles (upstream divided integers).
    _refuse_single(op)
    return call("divide", [x(op.left, dt.float64), x(op.right, dt.float64)])


def _floor_divide(x: Exprs, op: Any) -> Json:
    _refuse_single(op)
    if op.left.dtype.is_integer() and op.right.dtype.is_integer() and _floors():
        # The engine's own `//` (Polars's, `Profile.polars`).
        return floor_call("divide", [x(op.left, op.dtype), x(op.right, op.dtype)])
    if op.left.dtype.is_integer() and op.right.dtype.is_integer():
        # Floor division in integers, as `sverify.engine` compiles `//`. With
        # the signs apart, it is `(a + 1) / b - 1` for `a < 0 < b`, and
        # `(a - 1) / b - 1` for `b < 0 < a`: no step can overflow, which the
        # range analysis sees from the branch's condition (#202). Otherwise
        # the truncating quotient is the floor.
        t = op.dtype
        a, b = x(op.left, t), x(op.right, t)
        zero, one = literal(0, t), literal(1, t)

        def lt(u: Json, v: Json) -> Json:
            return call("lt", [u, v])

        def floor_apart(shift: str) -> Json:
            q = call("divide", [call(shift, [a, one]), b])
            return call("subtract", [q, one])

        return if_then(
            [
                (call("and", [lt(a, zero), lt(zero, b)]), floor_apart("add")),
                (call("and", [lt(zero, a), lt(b, zero)]), floor_apart("subtract")),
            ],
            call("divide", [a, b]),
        )
    q = call("divide", [x(op.left, dt.float64), x(op.right, dt.float64)])
    return cast_json(call("floor", [q]), op.dtype)


def _rounding(name: str) -> Callable[[Exprs, Any], Json]:
    # `CAST(FLOOR(x) AS <type>)` and friends, as Ibis's base compiler writes them.
    def rule(x: Exprs, op: Any) -> Json:
        if op.arg.dtype.is_floating() and exact(op.arg).is_decimal():
            return _rounded_decimal(x, op, name)
        args = [x(op.arg)]
        if getattr(op, "digits", None) is not None:
            args.append(x(op.digits))
        e = call(name, args)
        # The cast of `(d + f).round(2)` too, a decimal to Ibis and a double to its SQL (#6753).
        return e if same_type(exact(op.arg), op.dtype) else cast_json(e, op.dtype)

    return rule


def _variadic(name: str) -> Callable[[Exprs, Any], Json]:
    def rule(x: Exprs, op: Any) -> Json:
        t = exact(op)
        # The model takes decimals of one scale, so an untyped NULL gets it too.
        return call(
            name,
            [literal(None, t) if t.is_decimal() and a.dtype.is_null() else x(a, t) for a in op.arg],
        )

    return rule


def _clip(x: Exprs, op: Any) -> Json:
    """`LEAST` and `GREATEST` of the column and its bounds, in the column's
    type: Ibis types the result so, and its SQL computes `LEAST(1.9, i)` in
    the wider type (#4344). A bound of a wider type is refused, as is a float32
    constant that DuckDB reads as a DOUBLE (`1e-05`), and a decimal one
    of a larger scale; a decimal of more integer digits is rescaled exactly."""
    t = exact(op if op.dtype.is_floating() else op.arg)
    for bound in (op.lower, op.upper):
        if bound is None:
            continue
        b = exact(bound)
        shown = dt.float64 if b.is_decimal() and bound.dtype.is_float64() else b
        if not (t.is_float32() and b.is_decimal() or _fits(b, t)):
            raise Unsupported(
                f"clip() of a {t} column to a {shown} bound is not "
                "supported; cast the column to the bound's type, or the bound to the column's",
                construct="function clip",
            )
    arg = x(op.arg, t)
    for name, bound in (("least_skip_null", op.upper), ("greatest_skip_null", op.lower)):
        if bound is not None:
            arg = if_then([(call("is_null", [arg]), arg)], call(name, [x(bound, t), arg]))
    return arg


def _fits(bound: Any, t: Any) -> bool:
    """Whether `LEAST` of a `t` and a `bound` is a `t`, but for a decimal's
    integer digits."""
    if t.is_decimal() and bound.is_decimal():
        return bound.scale <= t.scale
    return same_type(_common(t, bound), t)


def _nullif(x: Exprs, op: Any) -> Json:
    """DuckDB's `NULLIF(a, b)` is `CASE WHEN a = b THEN NULL ELSE a END`: it
    compares at the common type and returns `a` itself (#4343). A float32
    constant with an exponent is a double there (#5483)."""
    a, b = exact(op.arg), exact(op.null_if_expr)
    if same_type(a, b) and same_type(a, _common_exact([op.arg, op.null_if_expr])):
        # A float32 constant from its decimal, rounded once.
        t = a if a.is_float32() else None
        return call("nullif", [x(op.arg), x(op.null_if_expr, t)])
    same = x(ops.Equals(op.arg, op.null_if_expr))
    return if_then([(same, literal(None, exact(op)))], x(op.arg))


def _between(x: Exprs, op: Any) -> Json:
    if _decimal_args(op.arg, op.lower_bound, op.upper_bound):
        a, lo, hi = x(op.arg), x(op.lower_bound), x(op.upper_bound)
    else:
        t = _common_exact([op.arg, op.lower_bound, op.upper_bound])
        a, lo, hi = x(op.arg, t), x(op.lower_bound, t), x(op.upper_bound, t)
    return between(a, lo, hi)


def _in_values(x: Exprs, op: Any) -> Json:
    t = _common_exact([op.value, *op.options])
    lits = [o.value if isinstance(o, ops.Literal) else None for o in op.options]
    ints = lits if op.value.dtype.is_integer() else None
    return in_values(x(op.value, t), [x(o, t) for o in op.options], ints)


def _if_else(x: Exprs, op: Any) -> Json:
    t = exact(op)
    return if_then([(x(op.bool_expr), x(op.true_expr, t))], x(op.false_null_expr, t))


def _searched_case(x: Exprs, op: Any) -> Json:
    t = exact(op)
    ifs = [(x(c), x(r, t)) for c, r in zip(op.cases, op.results, strict=True)]
    return if_then(ifs, x(op.default, t))


def _bucket(x: Exprs, op: Any) -> Json:
    """`x.bucket(edges)` as the `CASE` Ibis's SQL compiler makes of it."""
    # Internal to Ibis: a release that moves it breaks `bucket()` alone.
    from ibis.backends.sql.rewrites import lower_bucket

    return x(op.replace(lower_bucket), op.dtype)


def _simple_case(x: Exprs, op: Any) -> Json:
    # DuckDB reads `CASE b WHEN c` as `b = c`, one comparison for each case:
    # an integer against `9007199254740992.0` compares exactly (M16).
    r_t = exact(op)

    def equal(c: Any) -> Json:
        t = _common_exact([op.base, c])
        return call("equal", [x(op.base, t), x(c, t)])

    ifs = [(equal(c), x(r, r_t)) for c, r in zip(op.cases, op.results, strict=True)]
    return if_then(ifs, x(op.default, r_t))


def _is_nan(x: Exprs, op: Any) -> Json:
    # NULL for NULL, as Ibis's DuckDB SQL (`ISNAN(x)`) computes it (#2690).
    return call("is_nan", [x(op.arg)])


def _rounded_decimal(x: Exprs, op: Any, name: str) -> Json:
    """`floor`, `ceil` or `round` of a decimal that Ibis types a float64
    (`(i * 0.15).round(1)`), exactly as DuckDB: a cast to fewer decimal places
    rounds half away from zero, and one to an integer truncates
    (duckdb-decimal-round). Of a decimal column it is refused still (#27): its
    result would be a decimal, of a type Ibis leaves open."""
    a, (p, s) = x(op.arg), _digits(exact(op.arg), op.arg)
    if name == "round":
        digits = 0 if op.digits is None else getattr(op.digits, "value", None)
        if not isinstance(digits, int) or digits < 0:
            raise ProducerUnsupported(
                "round() of a number that DuckDB computes as a decimal needs a constant "
                "number of places, 0 or more",
                FLOAT_FIX,
                construct=op_construct(op),
            )
        if digits < s:
            a = cast_json(a, _decimal(p - s + digits + 1, digits))
        return cast_json(a, op.dtype)
    n = cast_json(a, op.dtype)
    beyond, step = ("lt", "subtract") if name == "floor" else ("gt", "add")
    return if_then([(call(beyond, [a, n]), call(step, [n, literal(1, op.dtype)]))], n)


def _double(v: float) -> Json:
    return literal(v, dt.float64)


def _log(x: Exprs, op: Any) -> Json:
    # Ibis's SQL: `LN(x)`, `LOG2(x)` or `LOG10(x)` for a constant base 2 or
    # 10, and `LN(x) / LN(b)` otherwise, which is Substrait's `logb(x, b)`.
    arg = x(op.arg, dt.float64)
    if op.base is None:
        return call("ln", [arg])
    # A float base, `2.0`, is `LN(x) / LN(2.0)` in Ibis's SQL (#4352, M47).
    if isinstance(op.base, ops.Literal) and op.base.dtype.is_integer() and op.base.value in (2, 10):
        return call(f"log{op.base.value}", [arg])
    return call("logb", [arg, x(op.base, dt.float64)])


def _sign(x: Exprs, op: Any) -> Json:
    # -1, 0 or 1 in the argument's type; NaN for NaN, which is tested first
    # (NaN is above every number).
    arg, t = x(op.arg), op.arg.dtype
    ifs = [
        (call("lt", [arg, literal(0, t)]), literal(-1, t)),
        (call("gt", [arg, literal(0, t)]), literal(1, t)),
    ]
    if t.is_floating():
        ifs.insert(0, (call("is_nan", [arg]), arg))
    return if_then(ifs, arg)


def _is_inf(x: Exprs, op: Any) -> Json:
    # Ibis's SQL: `NOT isnan(x) AND abs(x) = inf`, which is this.
    arg = x(op.arg, dt.float64)
    inf = [call("equal", [arg, _double(s * math.inf)]) for s in (1, -1)]
    return call("or", inf)


def _bitwise(name: str) -> Callable[[Exprs, Any], Json]:
    def rule(x: Exprs, op: Any) -> Json:
        if "shift" in name and not op.dtype.is_int64():
            # Narrower shifts lose bits at their own width.
            raise Unsupported(
                f"shifts of {op.dtype} are not supported; cast to int64", construct="SHIFT"
            )
        return call(name, [x(op.left, op.dtype), x(op.right, op.dtype)])

    return rule


class DecimalDiv(ops.Value):
    """`left / right`, a decimal by an integer, at the scale of the decimal
    type `to`, rounded half away from zero (`sverify_decimal_div`). Ibis has
    no such operation: `sverify._linear` finishes a decimal `AVG` with it
    from the group's sum and count, as the model computes the `AVG`
    (`Parse.decimalAvgs`)."""

    left: ops.Value
    right: ops.Value
    to: dt.DataType

    shape = rlz.shape_like("left")

    @property
    def dtype(self) -> Any:
        return self.to


def _decimal_div(x: Exprs, op: Any) -> Json:
    j = call("sverify_decimal_div", [x(op.left), x(op.right)])
    j["scalarFunction"]["outputType"] = type_json(op.to)
    return j


def _xor(x: Exprs, op: Any) -> Json:
    # `(a AND NOT b) OR (NOT a AND b)`: NULL where either is.
    a, b = x(op.left), x(op.right)
    return call("or", [call("and", [a, call("not", [b])]), call("and", [call("not", [a]), b])])


register(
    {
        ops.Field: _field,
        ops.Literal: _literal,
        ops.Alias: lambda x, op: x(op.arg),  # a name, not another value
        AsIbis: lambda x, op: x(op.arg),
        ops.Add: _arith("add"),
        ops.Subtract: _arith("subtract"),
        ops.Multiply: _arith("multiply"),
        ops.Modulus: _modulus,
        ops.Power: _power,
        ops.Divide: _divide,
        ops.FloorDivide: _floor_divide,
        ops.Negate: _unary("negate"),
        ops.Abs: _unary("abs"),
        ops.Ceil: _rounding("ceil"),
        ops.Floor: _rounding("floor"),
        ops.Round: _rounding("round"),
        ops.Equals: _compare("equal"),
        ops.NotEquals: _compare("not_equal"),
        ops.Less: _compare("lt"),
        ops.LessEqual: _compare("lte"),
        ops.Greater: _compare("gt"),
        ops.GreaterEqual: _compare("gte"),
        ops.IdenticalTo: _compare("is_not_distinct_from"),
        ops.And: _logical("and", ops.And),
        ops.Or: _logical("or", ops.Or),
        ops.Not: _unary("not"),
        ops.IsNull: _unary("is_null"),
        ops.NotNull: _unary("is_not_null"),
        ops.Between: _between,
        ops.InValues: _in_values,
        ops.IfElse: _if_else,
        ops.SearchedCase: _searched_case,
        ops.SimpleCase: _simple_case,
        ops.Bucket: _bucket,
        ops.Coalesce: _variadic("coalesce"),
        ops.Greatest: _variadic("greatest_skip_null"),
        ops.Least: _variadic("least_skip_null"),
        ops.NullIf: _nullif,
        ops.Clip: _clip,
        ops.IsNan: _is_nan,
        # Elementary functions of doubles (an integer argument is converted) and
        # bitwise operations (`core/Sverify/Core/Numeric.lean`): the function table's.
        **table_rules("core", {"int.bit": _bitwise, "int.shift": _bitwise}),
        ops.Log: _log,
        # `COT(x)` is `1 / tan(x)` in IEEE division, so `cot(0)` is `inf`;
        # `DEGREES` and `RADIANS` multiply by `180 / π` and `π / 180`.
        ops.Cot: lambda x, op: ieee_divide(_double(1.0), call("tan", [x(op.arg, dt.float64)])),
        ops.Degrees: lambda x, op: call(
            "multiply", [x(op.arg, dt.float64), _double(180 / math.pi)]
        ),
        ops.Radians: lambda x, op: call(
            "multiply", [x(op.arg, dt.float64), _double(math.pi / 180)]
        ),
        ops.E: lambda x, op: _double(math.e),
        ops.Pi: lambda x, op: _double(math.pi),
        ops.Sign: _sign,
        ops.IsInf: _is_inf,
        # `~x` is `x XOR -1`.
        ops.BitwiseNot: lambda x, op: call("bitwise_xor", [x(op.arg), literal(-1, op.dtype)]),
        ops.Xor: _xor,
        DecimalDiv: _decimal_div,
        AsFloat: lambda x, op: x(op.arg),
        Declared: lambda x, op: x(op.arg, op.dtype if _undeclared(op.arg) else None),
    }
)


register_refusals(
    {
        "RandomScalar": _NONDETERMINISTIC,
        "RandomUUID": _NONDETERMINISTIC,
        "RowID": "the row id is the engine's own, so it differs between engines",
        "ScalarParameter": "in the query, pass params={param: value} to verify, which proves "
        "the transform for that value; params= binds the query only, so in a condition write "
        "the value itself (#354)",
    }
)
