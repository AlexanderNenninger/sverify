"""What the lift's rules build with (`sverify.sql_lift`): the generated lift
table, the lifted expression `E` and its `Column`s, calls (`fn`), the tables
of aggregates and clauses, and the registries each area fills: `RULES` (with
`register`), `ANONYMOUS`, `PARSE_REWRITES`, `SOURCES`, `JOIN_METHODS` and
`AGG_RULES`."""

from __future__ import annotations

import copy
import dataclasses
import functools
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from decimal import Decimal, localcontext
from enum import Enum
from fractions import Fraction
from typing import TYPE_CHECKING, Any

import ibis.expr.datatypes as dt
import sqlglot.expressions as sge

from sverify import _decimals, _functions
from sverify._checker import per_install
from sverify.plan_json import (
    Json,
    SqlUnsupported,
    anchor,
    call,
    called,
    cast_json,
    column_of,
    field_ref,
    if_then,
    literal,
    type_json,
    typed_call,
)
from sverify.sql_lift.surface import CONSTANT_FIX

if TYPE_CHECKING:
    from sverify.sql_lift._base import _Lift

# --------------------------------------------------------------------------
# The generated lift (#268)
#
# With DuckDB's semantics, the constructs the generated lift table covers are
# lifted as the table says: Lean generates each entry and proves it means
# what DuckDB computes (`engines/duckdb/Sverify/DuckDB/Lift.lean`), NaN and ±inf
# included, and `substrait-check --lift-table` exports it. The rules below
# that say "pending generation" are still written by hand.


@dataclasses.dataclass(frozen=True)
class LiftTable:
    """`substrait-check --lift-table`: the generated lift, by semantics.

    Attributes:
        functions: The templates' function anchors: the functions' names.
        scalars: By the table's semantics (`"duckdb"`, `"duckdb-portable"`, `"spark"`,
            `"spark-portable"`: `Surface.generated`), then by construct (`"DOUBLE / DOUBLE"`): the
            entry, with its `args` and `result` types and its `template` or
            why it is `refused`.
        aggregates: By the table's semantics, then by construct
            (`"avg(BIGINT)"`): its `measures` and the `finish` over them.
    """

    functions: Mapping[int, str]
    scalars: Mapping[str, Mapping[str, Json]]
    aggregates: Mapping[str, Mapping[str, Json]]


def lift_table() -> LiftTable:
    """The generated lift table of the checker in use (`_checker.lean_table`)."""
    from sverify._checker import tables_at

    return _lift_table(tables_at())


@functools.lru_cache(maxsize=4)
def _lift_table(at: object) -> LiftTable:
    from sverify._checker import lean_table

    raw = lean_table("lift-table")
    scalars: dict[str, dict[str, Json]] = {}
    for e in raw["lift"]:
        scalars.setdefault(e["semantics"], {})[e["construct"]] = e
    aggregates: dict[str, dict[str, Json]] = {}
    for e in raw["aggregates"]:
        if e["aggregate"] is not None:
            aggregates.setdefault(e["semantics"], {})[e["construct"]] = e["aggregate"]
    return LiftTable(
        {f["anchor"]: f["name"].split(":")[0] for f in raw["functions"]}, scalars, aggregates
    )


#: The table's types.
_TABLE_TYPES: dict[str, Any] = {
    "i8": dt.int8,
    "i64": dt.int64,
    "fp64": dt.float64,
    "boolean": dt.boolean,
}


def _instantiate(template: Any, args: Sequence[Json]) -> Any:
    """A template (or a part of one) with its field references `i` replaced
    by `args[i]`, and its functions anchored in the plan being built."""
    if isinstance(template, list):
        return [_instantiate(t, args) for t in template]
    if not isinstance(template, dict):
        return template
    if (i := column_of(template)) is not None:
        return copy.deepcopy(args[i])
    out: dict[str, Any] = {k: _instantiate(v, args) for k, v in template.items()}
    if "functionReference" in out:
        functions: Mapping[int, str] = lift_table().functions
        out["functionReference"] = anchor(functions[out["functionReference"]])
    return out


def _table_semantics(lf: _Lift) -> str:
    """The generated table's semantics of the lift's profile.

    Raises:
        Unsupported: The dialect has no generated lift table.
    """
    found = lf.surface.generated.get(lf.profile.name)
    if found is None:
        raise SqlUnsupported(
            f"{lf.surface.title} SQL reads this construct only through a generated lift, "
            "which it does not have yet",
            issue=lf.surface.issue,
            construct="GENERATED LIFT",
        )
    return found


def _generated(lf: _Lift, construct: str, args: Sequence[E]) -> E:
    """`construct` of `args` as the generated table lifts it under the lift's
    semantics (the arguments brought to its types first). Each entry is proved
    to mean the function under that semantics; under the portable profile it also
    gives the dialect's value wherever it gives a value (D54,
    `liftReference_refines_duckdb`, #2008; `liftSparkReference_refines_spark`,
    #3120). Raises `Unsupported` where the table refuses it, and where the
    dialect has no generated table."""
    semantics = _table_semantics(lf)
    entry = lift_table().scalars[semantics].get(construct)
    if entry is None:
        raise SqlUnsupported(
            f"{lf.surface.title} SQL has no generated lift of {construct} yet",
            issue=lf.surface.issue,
            construct=f"function {construct.lower()}",
        )
    if "refused" in entry:
        raise SqlUnsupported(
            f"{construct}: {entry['refused']}", construct=f"function {construct.lower()}"
        )
    ts = [_TABLE_TYPES[a] for a in entry["args"]]
    js = [lf.to(a, t).json for a, t in zip(args, ts, strict=True)]
    # An argument the template names more than once, and evaluates on every
    # row, is bound to a column first (#1952).
    shared = _shareable(semantics, construct)
    js = [lf.share(j) if i in shared else j for i, j in enumerate(js)]
    return E(_instantiate(entry["template"], js), _TABLE_TYPES[entry["result"]])


@per_install(maxsize=1024)
def _shareable(semantics: str, construct: str) -> frozenset[int]:
    """The arguments of `construct`'s template that it names more than once
    and evaluates on every row: those in its first condition or outside any
    `CASE`, and the first operand of an `and` or `or` (the second is
    evaluated only where the first does not decide)."""
    template = lift_table().scalars[semantics][construct]["template"]
    functions = lift_table().functions
    refs: list[int] = []

    def count(t: Any) -> None:
        if isinstance(t, list):
            for x in t:
                count(x)
        elif isinstance(t, dict):
            if (i := column_of(t)) is not None:
                refs.append(i)
            else:
                for v in t.values():
                    count(v)

    def always(t: Any) -> set[int]:
        if not isinstance(t, dict):
            return set()
        if (i := column_of(t)) is not None:
            return {i}
        if "ifThen" in t:
            return always(t["ifThen"]["ifs"][0]["if"])
        if "cast" in t:
            return always(t["cast"]["input"])
        if "scalarFunction" in t:
            f = t["scalarFunction"]
            args = [a["value"] for a in f["arguments"]]
            if functions[f["functionReference"]] in ("and", "or"):
                args = args[:1]
            return set().union(*(always(a) for a in args))
        return set()

    count(template)
    return frozenset(i for i in always(template) if refs.count(i) > 1)


def _is_call(j: Json) -> bool:
    """Whether `j` is a function call, or casts one."""
    while isinstance(j, dict) and "cast" in j:
        j = j["cast"]["input"]
    return isinstance(j, dict) and "scalarFunction" in j


def _fields(j: Any) -> set[int]:
    """The input columns an expression reads."""
    if isinstance(j, list):
        return set().union(*(_fields(x) for x in j))
    if not isinstance(j, dict):
        return set()
    sel = j.get("selection")
    if isinstance(sel, dict) and "rootReference" in sel:
        # A column, or a reference into one of its values.
        return {sel["directReference"]["structField"].get("field", 0)}
    return set().union(*(_fields(v) for v in j.values()))


def _with_shared(rel: Json, width: int, shared: list[Json]) -> Json:
    """`rel` with the bound arguments appended as columns `width`, `width +
    1`, …: each projection appends those that read no column of its own."""
    group: list[Json] = []
    for j in shared:
        if any(f >= width for f in _fields(j)):
            rel = {"project": {"input": rel, "expressions": group}}
            width, group = width + len(group), []
        group.append(j)
    return {"project": {"input": rel, "expressions": group}} if group else rel


def _subqueries_below(rel: Json, width: int, exprs: list[Json]) -> tuple[Json, list[Json]]:
    """`exprs`, a grouping's keys and measures over `rel`'s `width` columns, with each
    subquery in them read as a column of a projection of `rel`: the checker joins
    subqueries below a filter or a projection only. Equal ones are one column."""
    found: list[Json] = []

    def read(j: Any) -> Any:
        if isinstance(j, list):
            return [read(x) for x in j]
        if not isinstance(j, dict):
            return j
        if "subquery" not in j:
            return {k: read(v) for k, v in j.items()}
        if j not in found:
            found.append(j)
        return field_ref(width + found.index(j))

    out = read(exprs)
    return ({"project": {"input": rel, "expressions": found}} if found else rel), out


@dataclasses.dataclass(frozen=True)
class Measures:
    """An aggregate as measures and the value computed from their columns.

    Attributes:
        parts: Each measure's function name, argument and output type.
        finish: The aggregate's value from the measures' columns.
    """

    parts: list[tuple[str, list[Json], Any]]
    finish: Callable[[list[Json]], E]


def _generated_agg(lf: _Lift, name: str, a: E) -> Measures | None:
    """DuckDB's `avg` of an integer (the exact sum and the count, divided as
    doubles), and its `sum` and `avg` of a double (a sum with no domain error
    and the extremes, #341), as the generated table lifts them, or None with
    the portable semantics, whose rules are written by hand."""
    if lf.profile is not lf.surface.native:
        if lf.surface.generated and lf.profile.name not in lf.surface.generated:
            # The dialect's table states its own semantics only (Spark's): refused.
            _table_semantics(lf)
        return None
    if name == "avg" and a.type.is_integer():
        key, arg = "avg(BIGINT)", dt.int64
    elif name in ("sum", "avg") and a.type.is_floating():
        key, arg = f"{name}(DOUBLE)", dt.float64
    else:
        return None
    table = lift_table()
    agg = table.aggregates[_table_semantics(lf)][key]
    x = lf.to(a, arg).json
    parts = []
    for m in agg["measures"]:
        m = m["measure"]
        args = [_instantiate(v["value"], [x]) for v in m["arguments"]]
        out = _TABLE_TYPES[next(iter(m["outputType"]))]
        parts.append((table.functions[m["functionReference"]], args, out))
    names = [f for f, _, _ in parts]

    def finish(refs: list[Json]) -> E:
        value = _instantiate(agg["finish"], refs)
        if "count" not in names:
            return E(value, dt.float64)
        # A group whose values are all NULL has a count of 0 and a NULL sum,
        # so the quotient is NULL; the guard says so, for the check that
        # nothing divides by zero (#434).
        nonempty = call("gt", [refs[names.index("count")], literal(0, dt.int64)])
        return E(if_then([(nonempty, value)], literal(None, dt.float64)), dt.float64)

    return Measures(parts, finish)


# --------------------------------------------------------------------------
# Lifting


#: No Python value: the expression is not a constant.
_NO_VALUE = object()


#: The contexts where an integer literal takes a narrower integer operand's
#: type (`_Lift._integer_common`): the operators, and the functions that pick
#: one of their arguments. Each has a probe in `duckdb-coerce-int-literal-width`.
#: Comparisons, `IN` and `BETWEEN` compare exactly, so their type is not
#: observable.
_LITERAL_TYPED = frozenset(
    {
        "add", "subtract", "multiply", "//", "%", "CASE", "COALESCE", "greatest", "least",
        "nullif", "equal", "not_equal", "lt", "gt", "lte", "gte", "BETWEEN", "IN",
        "IS DISTINCT FROM",
    }
)  # fmt: skip


@dataclasses.dataclass
class E:
    """A lifted expression: its JSON, its type in the plan, and its value if
    it is a constant (which coercions write as a literal of the new type).

    `midnight`: DuckDB types it a TIMESTAMP, but it is always a date at
    midnight (`DATE + INTERVAL 1 DAY`, `date_trunc` of a DATE), so the plan
    holds the date, which groups, sorts and partitions as the timestamp. An
    operand of a function or operator (`_Lift.operand`) and an output column
    read it as the timestamp, cast from the date (`UnFn.dateTime`, #807,
    #4335).

    `literal`: an integer written in the query (with its sign), as DuckDB's
    binder types it: it takes the type of the other integer operand where it
    fits (`_Lift.common`). It stays one in parentheses, negated, and as the
    one argument of `coalesce`. A function's or a cast's result is not one,
    nor is a constant folded from other operands: `i8 + round(100)` and
    `i8 + (50 + 50)` are INTEGER (`duckdb-coerce-int-literal-width`).

    `whole_days`: an interval from columns that is a count of whole days
    (`n * INTERVAL 1 DAY`), so a DATE plus it is a date at midnight.

    `declared`: a column whose type the report gives as `type`
    (`Column.declared`). See `gives_type`."""

    json: Json
    type: Any
    value: Any = _NO_VALUE
    midnight: bool = False
    literal: bool = False
    whole_days: bool = False
    declared: bool = False

    @property
    def gives_type(self) -> bool:
        """Whether the plan's result has `type`: a declared column, a constant and a
        cast do. Any other integer is a BIGINT there (ruling 114)."""
        return self.declared or not self.json.keys().isdisjoint(("literal", "cast"))

    @property
    def constant(self) -> bool:
        return self.value is not _NO_VALUE


def read_once(sub: Sub) -> Sub:
    """`sub`, reading each operand once: a dialect's translation
    (`Surface.translations`) that types its operands before it hands the node
    to the shared rule doesn't read them twice."""
    seen: dict[int, E] = {}

    def once(n: sge.Expression) -> E:
        if id(n) not in seen:
            seen[id(n)] = sub(n)
        return seen[id(n)]

    return once


class Bound(dict):
    """The expressions that are columns of the relation an expression is
    over: each grouping expression and measure of an aggregate (`grouped`:
    any other column is refused), and each window function."""

    def __init__(self, items: Any = (), grouped: bool = False) -> None:
        super().__init__(items)
        self.grouped = grouped


class Range(Enum):
    """What the checker knows of the values of an integer expression."""

    NONE = "none"
    """Nothing: it can't show that a cast to a narrower type fits."""
    NULL = "null"
    """Each is NULL, so it knows no type and refuses a cast."""
    SOME = "some"
    """A range, from the type or the declared bounds of the columns read."""


@dataclasses.dataclass
class Column:
    table: str | None
    name: str
    type: Any
    shown: str | None = None
    """The name as DuckDB shows it, where its case differs from `name`:
    names resolve without case, and an output column keeps the case of its
    definition (a table's column, an alias as written) (#3116)."""
    declared: bool = False
    """The report gives the column `type`: a table's column, or an output of a
    SELECT that gives it (`E.gives_type`). Of the lists only one that a cast types, which the
    plan doesn't show (`Lifted.typed_lists`): the checker states the others' type."""
    range: Range = Range.NONE
    """What the checker knows of an integer column's values, or a list's elements (`range_of`)."""


#: The functions whose integer result the checker bounds by the ranges of their arguments:
#: those that give one of them, or a list of them, and arithmetic. `nullif` gives its first.
_PICKS = frozenset(
    {"coalesce", "greatest_skip_null", "least_skip_null", "nullif", "negate"}
    | {"list_prepend", "list_concat", "flatten"}
)
_ARITHMETIC = frozenset({"add", "subtract", "multiply", "abs"})

#: The aggregates and window functions it bounds by the range of their first argument.
_BOUNDED = frozenset(
    {"min", "max", "any_value", "arg_min", "arg_max", "mode", "quantile_disc", "lag", "lead"}
    | {"first", "last", "first_value", "last_value", "nth_value", "array_agg"}
)


def joint_range(ranges: Iterable[Range]) -> Range:
    """The range of a value that is one of several, of `ranges`."""
    rs = set(ranges)
    if not rs or Range.NONE in rs:
        return Range.NONE
    return Range.SOME if Range.SOME in rs else Range.NULL


def range_of(j: Json, scope: Sequence[Column]) -> Range:
    """What the checker knows of the values of the integer `j` over the columns `scope`, or
    of the elements of the list `j`.
    `NONE` for every form not listed here: a cast the lift adds there would leave a query
    unproved that is proved without it."""
    if (i := column_of(j)) is not None:
        return scope[i].range if i < len(scope) else Range.NONE
    if (value := j.get("literal")) is not None:
        if "list" in value:
            return joint_range(range_of({"literal": v}, ()) for v in value["list"]["values"])
        return Range.NULL if "null" in value or "emptyList" in value else Range.SOME
    if (ref := j.get("selection")) is not None and "expression" in ref:
        element = ref["directReference"].get("listElement")
        found = element is not None and "child" not in element
        return range_of(ref["expression"], scope) if found else Range.NONE
    if "cast" in j:
        value = j["cast"]["input"]
        given = value.get("scalarFunction", {}).get("outputType", {})
        if not given.keys().isdisjoint(("fp32", "fp64")):
            return Range.SOME  # `CAST(floor(x) AS SMALLINT)`: proved to fit, or no verdict is
        return range_of(value, scope)
    if (case := j.get("ifThen")) is not None:
        return joint_range(
            range_of(v, scope) for v in (*(c["then"] for c in case["ifs"]), case["else"])
        )
    for kind in ("scalarFunction", "windowFunction", "measure"):
        if (f := j.get(kind)) is not None:
            args = [a["value"] for a in f.get("arguments", ()) if "value" in a]
            name = called(f)
            if kind != "scalarFunction":
                known = name in _BOUNDED
                args = args[:1]
            else:
                known = name in _PICKS or name in _ARITHMETIC
                # `x % 3` and `x // 3` by the constant; the checker has no range for a column's.
                known |= name in ("modulus", "divide") and "literal" in args[1]
                args = args[:1] if name == "nullif" else args
            found = joint_range(range_of(a, scope) for a in args) if known else Range.NONE
            # Of `NULL + NULL` or `max(NULL)` it knows no type either.
            return found if name in _PICKS or found is Range.SOME else Range.NONE
    return Range.NONE


#: Integer widths as DuckDB's decimals: `DECIMAL(p, 0)` holding each.
_INT_DIGITS = {8: 3, 16: 5, 32: 10, 64: 19}

#: Measures and the Substrait function each lifts to, from the aggregates'
#: table (`sverify._functions.AGGREGATES`). A dialect's own node joins it
#: (`blackbox.py`).
_AGGREGATES: dict[type, str] = {
    getattr(sge, node): a.name for a in _functions.AGGREGATES for node in a.lift
}

#: The aggregates that take their rows in the order of their ORDER BY,
#: which `_Lift.ordered` reads (#810).
_ORDERED = {a.name for a in _functions.AGGREGATES if a.ordered}

#: The aggregates that need every value of a group, which `_Lift.holistic`
#: reads (#53).
_HOLISTIC = {a.name for a in _functions.AGGREGATES if a.holistic}

#: The variance family's population measures; the others are a sample's.
_POPULATION = (sge.VariancePop, sge.StddevPop)

#: Aggregates of a pair of values.
_PAIRED = {a.name for a in _functions.AGGREGATES if a.paired}

#: Joins with a condition, by SQLGlot's (side, kind).
#: The arguments of a table or subquery in FROM that the lift reads.
_SOURCE_ARGS = {"this", "alias", "db", "catalog"}
_JOIN_ARGS = {"this", "on", "side", "kind", "using", "method"}

_JOIN_TYPES = {
    ("", ""): "JOIN_TYPE_INNER",
    ("", "INNER"): "JOIN_TYPE_INNER",
    ("LEFT", ""): "JOIN_TYPE_LEFT",
    ("LEFT", "OUTER"): "JOIN_TYPE_LEFT",
    ("RIGHT", ""): "JOIN_TYPE_RIGHT",
    ("RIGHT", "OUTER"): "JOIN_TYPE_RIGHT",
    ("FULL", ""): "JOIN_TYPE_OUTER",
    ("FULL", "OUTER"): "JOIN_TYPE_OUTER",
    ("", "SEMI"): "JOIN_TYPE_LEFT_SEMI",
    ("LEFT", "SEMI"): "JOIN_TYPE_LEFT_SEMI",
    ("", "ANTI"): "JOIN_TYPE_LEFT_ANTI",
    ("LEFT", "ANTI"): "JOIN_TYPE_LEFT_ANTI",
}


def _find(col: sge.Column, scope: list[Column]) -> list[int]:
    """The columns of `scope` that `col` names."""
    return [
        i
        for i, c in enumerate(scope)
        if c.name == col.name and (not col.table or c.table == col.table)
    ]


def _resolved(node: sge.Expression, inner: list[Column], scope: list[Column]) -> sge.Expression:
    """`node` with each column renamed to the one it names, the inner query's
    first: `__inner.cJ` for `inner[J]`, else `__outer.cI` for `scope[I]`."""

    def rename(n: sge.Expression) -> sge.Expression:
        if not isinstance(n, sge.Column):
            return n
        if found := _find(n, inner):
            side, i = "__inner", found[0]
        elif found := _find(n, scope):
            side, i = "__outer", found[0]
        else:
            return n
        return sge.column(f"c{i}", table=side)

    return node.transform(rename)


def _and(parts: list[sge.Expression]) -> sge.Expression:
    """The conjunction of `parts`."""
    out = parts[0]
    for c in parts[1:]:
        out = sge.And(this=out, expression=c)
    return out


def _conjuncts(node: sge.Expression) -> list[sge.Expression]:
    """The top-level conjuncts of a condition, through parentheses."""
    if isinstance(node, sge.Paren):
        return _conjuncts(node.this)
    if isinstance(node, sge.And):
        return _conjuncts(node.this) + _conjuncts(node.expression)
    return [node]


#: The arguments of a SELECT the lift reads; any other one set is refused.
#: The expressions that evaluate every operand on every row they are evaluated
#: on, through which `_Lift.share` may bind an argument below the SELECT list.
_STRICT = frozenset(
    {
        sge.Add,
        sge.Sub,
        sge.Mul,
        sge.Div,
        sge.IntDiv,
        sge.Mod,
        sge.Pow,
        sge.Neg,
        sge.Paren,
        sge.Cast,
        sge.TryCast,
        sge.Column,
        sge.Literal,
        sge.Alias,
        # The operand and the lower bound are evaluated on every row; `_between`
        # keeps the upper bound out of what is bound.
        sge.Between,
        # `time_bucket`'s width and origin are constants; its timestamp is read on every row.
        sge.DateBin,
    }
)

_SELECT_ARGS = {
    "with_",
    "expressions",
    "from_",
    "joins",
    "where",
    "group",
    "having",
    "order",
    "limit",
    "offset",
    "distinct",
}

#: The clauses of the queries SQLGlot reads that the subset lacks, by name.
#: The SELECT clauses the lift refuses, each with its rewrite or issue.
_CLAUSES = {
    "qualify": ("QUALIFY", "filter the window's column in a subquery (#319)"),
    "laterals": ("LATERAL", "write it as a join (#813)"),
    "pivots": ("PIVOT", "write one aggregate per value, SUM(CASE WHEN k = v THEN x END)"),
}

_ONLY_SELECT = "{} is not supported; only SELECT queries are: write it as a SELECT"


def _option(name: str, value: str) -> Json:
    return {"name": name, "preference": [value]}


def _partial_sums(lf: _Lift, a: E, acc: Any, invocation: str) -> list[Json]:
    """The sums of `a`'s positive and of its negative values at `acc`
    (`Surface.partial_sums`, ruling 400 R2-R3). Every partial sum an engine
    forms, in any order and over any partitioning, is the sum of a sublist, so
    it lies between the two, and the order that adds the positive values first
    reaches each: no order's partial sum leaves `acc` exactly where both fit
    it. Each raises past `acc` as the portable profile's `SUM` does, where some order
    of the engine's raises, and adds nothing to the aggregate's value."""
    zero = literal(Decimal(0) if a.type.is_decimal() else 0, a.type)
    value = cast_json(a.json, acc)
    out = []
    for cmp in ("gt", "lt"):
        part = if_then([(fn(cmp, [a.json, zero], dt.boolean), value)], literal(None, acc))
        out.append(
            {
                "functionReference": anchor("sum"),
                "arguments": [{"value": part}],
                "outputType": type_json(acc),
                "options": _overflow(lf, acc),
                "invocation": invocation,
            }
        )
    return out


def fn(name: str, args: list[Json], out: Any, options: Sequence[Json] = ()) -> Json:
    """A call of `name` with its output type and options written out."""
    c = typed_call(name, args, out)
    if options:
        c["scalarFunction"]["options"] = list(options)
    return c


def null_as(j: Json, t: Any) -> Json:
    """The value `j`, which is always NULL (its `E.type` is), as a `t`: DuckDB types
    a `CASE` or `COALESCE` of NULLs `"NULL"`, and brings it to the type it is used
    at. The conditions stay, for the errors they may raise."""
    if (case := j.get("ifThen")) is not None:
        pairs = [(c["if"], null_as(c["then"], t)) for c in case["ifs"]]
        return if_then(pairs, null_as(case["else"], t))
    return literal(None, t)


def _digits(t: Any) -> tuple[int, int]:
    """`(precision, scale)` of a decimal or an integer, as DuckDB widens it."""
    if t.is_decimal():
        return t.precision, t.scale
    return _INT_DIGITS[t.nbytes * 8], 0


def _numeric(t: Any) -> bool:
    return t.is_integer() or t.is_float64() or t.is_decimal()


# -- expression rules -------------------------------------------------------

Sub = Callable[[sge.Expression], E]
#: A rule lifts one node type: `rule(lf, node, sub, scope)`.
Rule = Callable[..., E]

#: The rule of each node type. Each area (`sql_lift/<area>.py`) registers its
#: own; `sverify.sql_lift` imports them all.
RULES: dict[type, Rule] = {}

#: The rules of the calls SQLGlot reads as `Anonymous`, by lower-cased name:
#: the black boxes' (`blackbox.py`). SQLGlot's compiled build (`sqlglot[c]`)
#: makes no instance of a subclass of its nodes, so these calls keep the
#: node SQLGlot gives them and are told apart by name (#3205).
ANONYMOUS: dict[str, Rule] = {}

#: Rewrites of the parsed tree, before its functions are checked: the black
#: boxes' (`blackbox.py`, #325) give their calls nodes under their own names. Each
#: names the node types it rewrites, and a tree with none of them skips it;
#: None runs it on every tree.
PARSE_REWRITES: list[tuple[Callable[[sge.Expr], sge.Expr], tuple[type, ...] | None]] = []

#: The relations in FROM of other node types (`VALUES`), each area's: the
#: relation and its columns, `rule(lf, node)`.
SOURCES: dict[type, Callable[[_Lift, Any], tuple[Json, list[Column]]]] = {}

#: The joins with a method (`ASOF`), by the method: the relation joined with
#: `join`'s right side and its columns, `rule(lf, rel, scope, join)`.
JOIN_METHODS: dict[str, Callable[[_Lift, Json, list[Column], Any], tuple[Json, list[Column]]]] = {}

#: The aggregates of nodes of their own (the black boxes', #325), each also in
#: `_AGGREGATES`: the Substrait function and output type of a measure, from
#: the node and its lifted argument.
AGG_RULES: dict[type, Callable[[_Lift, sge.Expression, E], tuple[str, Any]]] = {}


def register(rules: Mapping[type, Rule]) -> None:
    """Add one area's rules to `RULES`; each node type has one rule."""
    if dup := RULES.keys() & rules.keys():
        raise ValueError(f"rules registered twice: {sorted(t.__name__ for t in dup)}")
    RULES.update(rules)


def _scales_exactly(v: float, t: Any) -> bool:
    """Whether `v * 10^s` in doubles is the exact product, for a `DECIMAL(p, s)` `t`, and is
    below `10^p` as a double, where the cast ends (ruling 546)."""
    if not math.isfinite(v):
        return False
    product = Fraction(v) * 10**t.scale
    try:
        exact = float(10**t.scale) == 10**t.scale and float(product) == product
    except OverflowError:
        return False
    return exact and abs(product) < float(10**t.precision)


def _fits(v: Any, t: Any) -> bool:
    """Whether the value `v` is one of `t`'s: an integer in its bounds, a
    decimal with at most its digits."""
    if t.is_integer():
        return isinstance(v, int) and t.bounds.lower <= v <= t.bounds.upper
    if t.is_decimal():
        d = Decimal(v)
        with localcontext(_decimals.EXACT):
            # The size first: `quantize` raises on a number past its digits.
            if not d.is_finite() or abs(d) >= Decimal(1).scaleb(t.precision - t.scale):
                return False
            return d.quantize(Decimal(1).scaleb(-t.scale)) == d
    return True


def _overflow(lf: _Lift, t: Any) -> list[Json]:
    """`overflow` for exact arithmetic (integers, decimals) at the declared
    width; doubles have none."""
    return [] if t.is_float64() else [_option("overflow", lf.profile.overflow)]


def _count(node: sge.Expression, what: str) -> int:
    if isinstance(node, sge.Literal) and not node.is_string and node.this.isdigit():
        return int(node.this)
    raise SqlUnsupported(
        f"{what} must be a non-negative integer constant",
        CONSTANT_FIX,
        construct=f"{what}",
    )
