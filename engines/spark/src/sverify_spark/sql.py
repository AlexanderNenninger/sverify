"""Spark's SQL as sverify's lift reads it (#866): its `Surface` and the
profile its own semantics is, and the front end `sverify_spark.PLUGIN`
registers. The lift itself is shared (`sverify.sql_lift`), and reading needs
no JVM: this module imports no `pyspark`.

A query means what Spark 4.3 computes under every setting of the Spark profile
(`ASSUMES`), ANSI mode among them (D73). The lift reads a construct only where
a Spark fact states what Spark computes for it (`RULES`, ruling 288 H1), over
integers, booleans and strings (`values`); everything else is refused, naming
#3499 (`ISSUE`). `sum` of an integer is a `BIGINT` (spark-sum-int), a `CAST` between
integers raises where the value doesn't fit (spark-cast-int-narrow), and a
string constant cast to an integer folds to the value Spark parses (`_cast`,
spark-cast-string). Doubles it reads in comparisons, `min`, `max`, keys,
`CASE`, `IF`, `COALESCE` and negation, where Spark computes the portable profile's
value (spark-nan-equality, spark-nan-order, spark-zero-order,
spark-exec-evaluation-order, spark-negated-nan-literal), and in arithmetic,
`CAST(DOUBLE AS BIGINT)`, `sum` and `avg`, through Spark's generated Lean tables
(`substrait-check --lift-table`): under semantics `"spark"` each entry is
proved to mean what `Profile.spark` computes (`SparkFn` in
`engines/spark/Sverify/Spark/SQL.lean`); under `"portable"` what the portable semantics
computes, which is Spark's value wherever the portable semantics gives one
(`liftSparkReference_refines_spark`, D54).
Decimals it reads where Spark computes the portable profile's value: `+`, `-`, `*`
and `%` at Spark's result type where that keeps the exact scale
(`_arithmetic`), negation, comparisons and keys where the common type fits 38
digits, `sum`, and a `CAST` to a decimal that keeps the scale or
widens it (spark-decimal-arith, spark-decimal-compare-scale, spark-sum-decimal,
spark-cast-decimal).
A `sum` or `avg` adds into an accumulator where a partial sum may raise by the
order of the rows: the plan states the sums of the positive and of the negative
values at the accumulator's type, which raise exactly where some order does
(`_partial_sums`, ruling 400).
The hand rules are tested Python:
their outside evidence is the replay of Spark's golden files (#2615).
"""

from __future__ import annotations

import collections
import dataclasses
import itertools
import re
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
from typing import Any

import ibis
import ibis.expr.datatypes as dt
import sqlglot.expressions as sge

from sverify import _decimals
from sverify._checker import per_install
from sverify.engines import UnsupportedError
from sverify.engines.plan import DECIMAL_MOD_38, avg_digits, mod_digits, sum_digits
from sverify.plan_json import decimal_dtype as _decimal
from sverify.sql_lift import (
    IS_PREDICATES,
    OVER,
    E,
    Lifted,
    Profile,
    SqlUnsupported,
    Surface,
    _number,
    _option,
    _overflow,
    fn,
    generated_elementary,
    ignore_argument,
    input_names,
    lift,
    literal,
    parse_schemas,
    read_once,
    transform_up,
)
from sverify.sql_lift import RULES as SHARED
from sverify_spark import SparkType

#: The `Profile` fields the lift reads from `Profile.spark`, by the (group,
#: option) of their row in `substrait-check --options`'s `choices.spark`.
PROFILE_OPTIONS: Mapping[str, tuple[str | None, str]] = {
    "overflow": (None, "overflow"),
    "on_division_by_zero": (None, "on_division_by_zero"),
    "min_mod_neg_one": (None, "min_mod_neg_one"),
    "float_division_by_zero": ("fp.div", "on_division_by_zero"),
}


@per_install(maxsize=1)
def spark_profile() -> Profile:
    """What Spark's functions do, as the lift reads them: `Profile.spark`'s
    one choice for each field of `PROFILE_OPTIONS`, read from the checker
    (ruling 288 H4). The other fields keep the portable profile's value and no rule
    that reads them is in `RULES`, since Spark's choice there is not one value
    (`domain_error`, `log_zero`, `corr_degenerate`).

    Raises:
        ValueError: The checker gives no single value for one of them.
    """
    from sverify.routes import _options_json

    rows = {(r["group"], r["option"]): r["choice"] for r in _options_json()["choices"]["spark"]}
    values = {}
    for name, (group, option) in PROFILE_OPTIONS.items():
        choice = rows.get((group, option)) or rows[(None, option)]
        found = choice.get("behaviours", [])
        if len(found) != 1:
            raise ValueError(f"Profile.spark's {option} ({group}) is not one value: {choice}")
        values[name] = found[0]
    return Profile("spark", **values)


#: The elementary functions of a double, by SQLGlot node class (`Log` holds `log10` and `log2`).
ELEMENTARY = ("Sqrt", "Exp", "Ln", "Log", "Sin", "Cos", "Tan", "Asin", "Acos", "Atan")

#: The issue a refusal of a construct the lift doesn't read yet names.
ISSUE = 3499

#: The constructs the lift reads in Spark's SQL, by SQLGlot node class, each
#: with the Spark fact (`engines/spark/facts/`) that states what Spark computes.
RULES: Mapping[str, str] = {
    # Relations; a `Subquery` as one, in FROM, a join or a set operation, and as
    # a scalar (spark-scalar-subquery); `IN` and `EXISTS` of one only in WHERE
    # (`_check_subqueries`)
    "Subquery": "spark-derived-table",
    "Exists": "spark-in-subquery",
    "Where": "spark-kleene",
    "Having": "spark-kleene",
    "Group": "spark-null-keys",
    "Join": "spark-null-keys",
    "Order": "spark-null-order",
    "Ordered": "spark-null-order",
    "Limit": "spark-sort-stability",
    "Distinct": "spark-set-operations",
    "Union": "spark-set-operations",
    "Intersect": "spark-set-operations",
    "Except": "spark-set-operations",
    # Values
    "Literal": "spark-literal-types",
    "Null": "spark-literal-types",
    "Boolean": "spark-literal-types",
    # Logic and comparisons
    "And": "spark-kleene",
    "Or": "spark-kleene",
    "Not": "spark-kleene",
    "In": "spark-kleene",
    "Between": "spark-kleene",
    "Is": "spark-is-null",
    "EQ": "spark-nan-equality",
    "NEQ": "spark-nan-equality",
    "NullSafeEQ": "spark-null-keys",
    "NullSafeNEQ": "spark-null-keys",
    "LT": "spark-nan-order",
    "LTE": "spark-nan-order",
    "GT": "spark-nan-order",
    "GTE": "spark-nan-order",
    "Case": "spark-exec-evaluation-order",
    "If": "spark-exec-evaluation-order",
    # Lazy, read as its `CASE` (`_lazy_coalesce`); an integer argument beside a
    # double widens (spark-implicit-casts)
    "Coalesce": "spark-exec-evaluation-order",
    # Integers; of doubles, the generated table's (spark-double-arith,
    # spark-double-modulus)
    "Add": "spark-int-arith",
    "Sub": "spark-int-arith",
    "Mul": "spark-int-arith",
    # Of a double, the sign flipped (spark-negated-nan-literal)
    "Neg": "spark-int-arith",
    "Mod": "spark-int-modulus",
    "Abs": "spark-int-abs",
    # The generated table's `/` of integers (spark-int-divide) or doubles
    # (spark-double-divide)
    "Div": "spark-int-divide",
    # The generated table's `CAST(DOUBLE AS BIGINT)` (ruling 304), read as ANSI's
    # `CAST` (`_ansi_cast`); to a decimal, spark-cast-decimal (`_decimal_cast`);
    # between integers, raising where the value doesn't fit (spark-cast-int-narrow);
    # a string constant to an integer, folded as Spark parses it (spark-cast-string, `_cast`)
    "Cast": "spark-cast-double-to-int",
    # The generated table's `name(DOUBLE)` (`TRANSLATIONS`): Spark's own domain
    # behaviour (spark-math-domain), each entry with its guard. `power` lifts under
    # `"portable"` only (ruling 389); `log10` and `log2` are SQLGlot's `Log` of a base.
    **dict.fromkeys(
        (*ELEMENTARY, "Pow"),
        "spark-math-domain",
    ),
    # `sign` and `signum` of a double: `Math.signum`, a DOUBLE (the generated table's
    # `sign(DOUBLE)`); of an integer, which Spark also gives as a DOUBLE, refused
    "Sign": "spark-sign",
    # Strings
    "DPipe": "spark-concat",
    # Aggregates
    # `count(x)` skips NULLs and is 0 on no rows (spark-sum-int, second note).
    "Count": "spark-sum-int",
    # The generated table's `sum` and `avg` of doubles and `avg` of integers (ruling 304);
    # `sum` of an integer (spark-sum-int) and `sum` and `avg` of a decimal
    # (spark-sum-decimal), with their partial sums (`_partial_sums`, ruling 400)
    "Sum": "spark-sum-double",
    "Avg": "spark-avg-double",
    "Min": "spark-nan-order",
    "Max": "spark-nan-order",
    # Windows (ruling 481 G1): the frame, the default one and peers
    # (spark-window-values); `IGNORE NULLS` as the shared rule reads it, of
    # `first_value` and `last_value`. What Spark rejects at analysis is refused
    # (`_check_windows`), and an aggregate over a window is read only as
    # `WINDOW_AGGREGATES` lists it.
    "Window": "spark-window-values",
    "WindowSpec": "spark-window-values",  # its RANGE offsets: spark-window-range
    "IgnoreNulls": "spark-window-values",
    **dict.fromkeys(("Lag", "Lead", "NthValue", "FirstValue", "LastValue"), "spark-window-values"),
    # The ranking functions; past 2^31 - 1 rows in a partition Spark raises where
    # they have a value (spark-rank-row-counter), and it types the INT ones
    # (`INT_RANKS`) INT
    **dict.fromkeys(
        ("RowNumber", "Rank", "DenseRank", "Ntile", "PercentRank", "CumeDist"), "spark-rank"
    ),
}

#: The ranking functions Spark types INT (spark-rank), read as the shared
#: function under a `CAST` to INT (ruling 481 amendment F): the checker proves
#: the cast under a row bound of at most 2^31 - 1 on the input (#4676).
INT_RANKS = (sge.RowNumber, sge.Rank, sge.DenseRank, sge.Ntile)

#: The functions read over a window that are not aggregates: Spark rejects the
#: ranking ones, `lag` and `lead` without an ORDER BY or with a frame of their
#: own (spark-window-analysis).
ORDERED_WINDOW_FUNCTIONS = (*INT_RANKS, sge.PercentRank, sge.CumeDist, sge.Lag, sge.Lead)
WINDOW_FUNCTIONS = (*ORDERED_WINDOW_FUNCTIONS, sge.NthValue, sge.FirstValue, sge.LastValue)


def _any(t: Any) -> bool:
    return True


#: The aggregates read over a window (ruling 481 G2, N3), by class: the window
#: fact that states its value over a frame, and the argument types it is read
#: at. `sum` and `avg` of doubles only (K3a): of an integer or a decimal Spark
#: sums into an accumulator whose partial sums raise by the frame's order
#: (spark-sum-int, spark-sum-decimal). `_check_windows` refuses any other
#: function over a window, and `values` an aggregate this does not read.
WINDOW_AGGREGATES: Mapping[str, tuple[str, Callable[[Any], bool]]] = {
    "Count": ("spark-window-values", _any),
    "Min": ("spark-window-values", _any),
    "Max": ("spark-window-values", _any),
    "Sum": ("spark-window-agg", lambda t: t.is_float64()),
    "Avg": ("spark-window-agg", lambda t: t.is_float64()),
}

#: The node classes with no meaning of their own: names, aliases, the clauses
#: that hold the others, parentheses, `*`, CTEs (inlined) and a `CAST`'s type
#: and its parameters (the cast's signature is checked in `values`).
SYNTAX = frozenset(
    {
        "Select",
        "From",
        "Table",
        "TableAlias",
        "Alias",
        "Identifier",
        "Column",
        "Star",
        "Paren",
        "With",
        "CTE",
        "DataType",
        "DataTypeParam",
    }
)


#: The predicates Spark binds looser than a comparison: all of its grammar's
#: (`predicate`), which apply to the whole comparison on their left, so
#: `a = b IN (x)` is `(a = b) IN (x)` (SG-14).
LOOSE = IS_PREDICATES | {"In", "Between", "Like", "ILike", "RegexpLike"}


def _ansi_cast(tree: Any) -> Any:
    """Read Spark's `CAST` as ANSI's: SQLGlot's Spark dialect parses it as
    `TryCast` (Spark's legacy reading), where under `SPARK_CONF`'s ANSI mode it
    raises (spark-cast-double-to-int). A written `TRY_CAST` (`safe`) stays a
    `TryCast`, which the lift does not read. A plain `TIMESTAMP` as the target, in a
    `CAST` or as a function, is refused: `spark.sql.timestampType` says which of
    two types it is (spark-temporal-literals). The literal `TIMESTAMP '…'`, a
    `Cast` to SQLGlot, stays."""
    for node in list(tree.find_all(sge.Cast)):
        cast = isinstance(node, sge.TryCast)
        if node.to.is_type(sge.DType.TIMESTAMPTZ if cast else sge.DType.TIMESTAMP):
            raise SqlUnsupported(
                f"{node.sql(dialect='spark')}: TIMESTAMP is TIMESTAMP_LTZ or TIMESTAMP_NTZ by "
                "the setting spark.sql.timestampType",
                hint="write CAST(… AS TIMESTAMP_NTZ) for a time without a zone, or "
                "CAST(… AS TIMESTAMP_LTZ) for an instant",
                construct="CAST",
            )
        if cast and not node.args.get("safe"):
            node.replace(sge.Cast(**node.args))
    return tree


def _count_of_nothing(tree: Any) -> Any:
    """Refuse `count()`: Spark 4.3 counts no argument as 0 (the golden file
    `count.sql.out` L127), where the lift reads it as `count(*)`."""
    for node in tree.find_all(sge.Count):
        if node.this is None and not node.expressions:
            raise SqlUnsupported(
                "count() of no argument is 0 in Spark; write count(*) for the rows",
                issue=ISSUE,
                construct="function count",
            )
    return tree


def _rejects(why: str, fix: str, construct: str = "WINDOW") -> SqlUnsupported:
    """A refusal of what Spark rejects when it analyses the query
    (spark-window-analysis)."""
    message = f"Spark rejects the query: {why}; {fix}"
    return SqlUnsupported(message, issue=ISSUE, construct=construct)


def _offset(value: Any, side: Any) -> int | None:
    """A frame bound's literal offset, signed (PRECEDING below 0), or None for
    UNBOUNDED, CURRENT ROW or anything else."""
    if not (isinstance(value, sge.Literal) and not value.is_string):
        return None
    n = int(value.this) if value.this.lstrip("-").isdigit() else None
    if n is None:
        return None
    return -n if str(side).upper() == "PRECEDING" else n


def _check_windows(tree: Any) -> Any:
    """Refuse the window queries Spark rejects at analysis, where the shared
    rule builds a plan (spark-window-analysis, ruling 481 L4 and N6), a
    function over a window the lift does not read on Spark (`WINDOW_AGGREGATES`,
    G2). Read the ranking functions
    Spark types INT under a `CAST` to INT (ruling 481 amendment F): the cast
    raises where Spark's counter does, past 2^31 - 1 rows."""
    for w in tree.find_all(sge.Window):
        order = w.find_ancestor(sge.Order, sge.Select)
        if isinstance(order, sge.Order) and isinstance(order.parent, sge.Query):
            raise _rejects(
                f"{w.sql(dialect='spark')} is a window function in an ORDER BY",
                "give it an alias in the SELECT and order by the alias",
                construct="ORDER BY",
            )
    ints: dict[int, sge.Window] = {}
    for select in tree.find_all(sge.Select):
        named = {d.this.name: d for d in select.args.get("windows") or []}
        # Its own: a nested query's windows are judged by that query (#5431).
        wins = [
            w
            for w in select.find_all(sge.Window)
            if w.arg_key != "windows" and w.find_ancestor(sge.Select) is select
        ]
        order = select.args.get("order")
        if wins and select.args.get("group") and order is not None:
            for agg in order.find_all(sge.AggFunc):
                if agg.find_ancestor(sge.Select) is select:
                    raise _rejects(
                        f"{agg.sql(dialect='spark')} in the ORDER BY of a GROUP BY query with a "
                        "window function",
                        "give the aggregate an alias in the SELECT and order by the alias",
                        construct="ORDER BY",
                    )
        for w in wins:
            f = w.this
            while isinstance(f, sge.IgnoreNulls | sge.RespectNulls | sge.Filter):
                f = f.this
            name = f.sql(dialect="spark")
            if not isinstance(f, WINDOW_FUNCTIONS) and type(f).__name__ not in WINDOW_AGGREGATES:
                raise SqlUnsupported(
                    f"{name} over a window is not read in Spark SQL yet; compute it in Ibis",
                    issue=ISSUE,
                    construct="WINDOW",
                )
            spec = w.args.get("spec")
            if (ref := w.args.get("alias")) is not None and ref.name not in named:
                raise _rejects(
                    f"the window {ref.name} is not defined",
                    "define it in the query's WINDOW clause, or write OVER (…)",
                )
            if w.args.get("alias") is not None and (
                w.args.get("partition_by") or w.args.get("order") or spec
            ):
                raise _rejects(
                    f"OVER ({w.args['alias'].name} …) adds to a named window",
                    "write the whole window in its WINDOW clause or its OVER (…)",
                )
            full = w
            seen = set()
            while (base := full.args.get("alias")) is not None and base.name not in seen:
                seen.add(base.name)
                full = named.get(base.name, full)
                if full is w or full.args.get("alias") is None:
                    break
            if isinstance(f, ORDERED_WINDOW_FUNCTIONS):
                if full.args.get("order") is None:
                    raise _rejects(
                        f"{name} needs an ORDER BY in its window", "add one to the OVER (…)"
                    )
                if full.args.get("spec") is not None:
                    raise _rejects(
                        f"{name} takes no window frame", "remove the ROWS or RANGE frame"
                    )
            if isinstance(f, INT_RANKS):
                ints[id(w)] = w
            spec = full.args.get("spec")
            if spec is None:
                continue
            lo = _offset(spec.args.get("start"), spec.args.get("start_side"))
            hi = _offset(spec.args.get("end"), spec.args.get("end_side"))
            if lo is not None and hi is not None and lo > hi:
                raise _rejects(
                    "the frame's lower bound lies after its upper bound",
                    "swap the two bounds",
                    construct="WINDOW FRAME",
                )
            # A RANGE offset needs one ORDER BY key. The shared rule reads it over
            # an integer key, with the raise of a bound past the key's type
            # (spark-range-offset-cast, spark-window-range).
            offsets = [spec.args.get("start"), spec.args.get("end")]
            if str(spec.args.get("kind") or "").upper() == "RANGE" and any(
                isinstance(b, sge.Expression) for b in offsets
            ):
                keys = full.args.get("order")
                n = len(keys.expressions) if keys is not None else 0
                if n != 1:
                    raise _rejects(
                        f"a RANGE frame with an offset has {n} ORDER BY keys",
                        "order the window by one integer key",
                        construct="WINDOW FRAME",
                    )
    for w in ints.values():
        # Wrapped in place, not copied, so a rank inside another window keeps its cast.
        cast = sge.Cast(to=sge.DataType.build("INT"))
        w.replace(cast)
        cast.set("this", w)
    return tree


#: What an argument of a ranking function may hold: Spark evaluates it, so one that
#: can raise (`rank(a / b)`) isn't read.
_NEVER_RAISES = (sge.Column, sge.Identifier, sge.Star, sge.Literal, sge.Count, sge.Max, sge.Min)


def _rank_arguments(tree: Any) -> Any:
    """Let the arguments of `rank(a) OVER (…)` pass: Spark takes them in `rank`,
    `dense_rank` and `percent_rank`, and ranks by the window's ORDER BY alone."""
    for node in tree.find_all(sge.Rank, sge.DenseRank, sge.PercentRank):
        plain = all(isinstance(n, _NEVER_RAISES) for e in node.expressions for n in e.walk())
        if plain and isinstance(node.parent, sge.Window):
            ignore_argument(node, "expressions")
    return tree


def _lazy_coalesce(tree: Any) -> Any:
    """Read `COALESCE(a, b, c)` as `CASE WHEN a IS NOT NULL THEN a WHEN b IS NOT
    NULL THEN b ELSE c END`: Spark evaluates an argument only on the rows the
    ones before it leave NULL, of every type (spark-exec-evaluation-order),
    where the model's `coalesce` evaluates each, and raises where a later one
    would. The `CASE` is lazy for every type but booleans: the portable semantics reads
    a boolean `CASE` eagerly (`Parse.eagerly`), which raises where Spark may
    not, so such a plan is unproved, never wrong. It names each argument but
    the last twice, which changes no value: a scalar gives one value per row,
    and the second evaluation runs only where the first gave that value."""

    def lazy(node: Any) -> Any:
        if not isinstance(node, sge.Coalesce) or not node.expressions:
            return node
        *first, last = [node.this, *node.expressions]
        ifs = [
            sge.If(this=sge.Not(this=sge.Is(this=a, expression=sge.Null())), true=a.copy())
            for a in first
        ]
        return sge.Case(ifs=ifs, default=last)

    # Children first, so a nested COALESCE is lazy too (#4351, L60).
    return transform_up(tree, lazy)


def _literal_sort_names(tree: Any) -> Any:
    """Read ``ORDER BY `1` `` beside `SELECT 1` as Spark does: a sort key's name
    binds to the output column of that name first, and Spark names an integer
    literal's column by its digits (the golden file `order-by-alias.sql.out`).
    The shared lift binds a name to a written alias or a column only, as DuckDB
    does, which rejects `ORDER BY "1"`; here the key becomes its output's
    ordinal. A name two outputs share stays as written: Spark raises on it as
    ambiguous, and the lift refuses it."""
    for select in tree.find_all(sge.Select):
        if (order := select.args.get("order")) is None:
            continue
        named = collections.Counter(e.alias_or_name for e in select.expressions)
        digits = {
            e.this: i
            for i, e in enumerate(select.expressions, 1)
            if isinstance(e, sge.Literal) and not e.is_string and e.this.isdigit()
        }
        for o in order.expressions:
            key = o.this
            bare = isinstance(key, sge.Column) and not key.table
            if bare and key.name in digits and named[key.name] == 1:
                key.replace(sge.Literal.number(digits[key.name]))
    return tree


#: Spark's one level of comparisons, left to right (sql-ref-operators.md),
#: that SQLGlot reads as two: equality below order (SG-18).
_EQUALITY = (sge.EQ, sge.NEQ)
_ORDER = (sge.LT, sge.LTE, sge.GT, sge.GTE)


def _comparison_chain(tree: Any) -> Any:
    """Refuse `a = b < c` and `a <> b < c`: Spark reads them left to right,
    `(a = b) < c`, where SQLGlot reads `a = (b < c)` (SG-18). `a < b = c` both
    read as `(a < b) = c`, and parentheses decide it either way."""
    for node in tree.find_all(*_EQUALITY):
        if isinstance(node.expression, _ORDER):
            raise SqlUnsupported(
                f"{node.sql('spark')} chains = or <> with an order comparison, which Spark "
                "reads left to right and SQLGlot does not (SG-18)",
                hint="put the comparison you mean first in parentheses",
                construct="COMPARISON",
            )
    return tree


#: Tokens that end an operand: a `+` after any other is a unary plus.
_OPERAND_ENDS = frozenset(
    {"NUMBER", "STRING", "VAR", "IDENTIFIER", "R_PAREN", "R_BRACKET", "NULL", "TRUE", "FALSE"}
    | {"END"}  # `CASE … END + 1` (#4351, L61)
)


def _check_unary_plus(query: str, tokens: Sequence[Any]) -> None:
    """Refuse a unary `+`: SQLGlot drops it (SG-12), where Spark reads
    `+ '1'` as the double 1.0 (the golden file `promoteStrings.sql.out`
    L3838)."""
    prev = None
    for t in tokens:
        if t.token_type.name == "PLUS" and (
            prev is None or prev.token_type.name not in _OPERAND_ENDS
        ):
            raise SqlUnsupported(
                "a unary + is not read in Spark SQL: SQLGlot drops it, where Spark casts a "
                "string under it to a double (SG-12)",
                hint="write the value without the +, or CAST it to the type you mean",
                construct="unary +",
            )
        prev = t


#: What stands before the `*` of a select list, and not before a product's.
_BEFORE_STAR = frozenset({"SELECT", "DISTINCT", "ALL", "COMMA", "DOT"})


def _check_select_list(query: str, tokens: Sequence[Any]) -> None:
    """Refuse a select list Spark rejects and SQLGlot reads (#5397): `EXCLUDE`,
    `REPLACE`, `RENAME` or `ILIKE` after a `*`, an `EXCEPT` without parentheses,
    and a comma with nothing after it, before FROM (TRAILING_COMMA_IN_SELECT), a
    closing parenthesis, another comma or the end."""
    types = [t.token_type.name for t in tokens] + ["END", "END"]
    for i, t in enumerate(types):
        if t == "COMMA" and types[i + 1] in ("FROM", "R_PAREN", "COMMA", "SEMICOLON", "END"):
            raise SqlUnsupported(
                "a comma with nothing after it, which Spark rejects",
                hint="drop the comma",
                construct="SELECT",
            )
        if t != "STAR" or i == 0 or types[i - 1] not in _BEFORE_STAR or types[i + 1] == "END":
            continue
        word = tokens[i + 1].text.upper()
        bare = types[i + 1] == "EXCEPT" and types[i + 2] != "L_PAREN"
        if bare or word in ("EXCLUDE", "REPLACE", "RENAME", "ILIKE"):
            raise SqlUnsupported(
                f"* {word}{' without parentheses' if bare else ''}, which Spark rejects",
                hint="write * EXCEPT (…) to leave columns out, or name the columns",
                construct=f"* {word}",
            )


#: The constructs that read a `TINYINT` or `SMALLINT`, where no literal stands
#: beside it: the lift would type one at the narrow type as DuckDB does, where
#: Spark widens it (`_plain`). `sum` returns a `BIGINT` (spark-sum-int), `count`
#: a `BIGINT`, and `CAST` checks the value against its target
#: (spark-cast-int-narrow).
NARROW = frozenset({"Column", "Paren", "Alias", "Sum", "Count", "Cast"})


def _narrow(t: Any) -> bool:
    """A `TINYINT` or a `SMALLINT`."""
    return t.is_integer() and t.nbytes < 4


def _check_two_argument_log(query: str, tokens: Sequence[Any]) -> None:
    """Refuse `LOG(base, x)`: SQLGlot reads it, and `log10(x)` and `log2(x)`, as the one
    node `Log(base, x)`, where Spark computes `log10` by `StrictMath.log10` and `log(b, x)` as
    `log(x) / log(b)` (spark-math-domain). The lift reads `log10` and `log2`, and cannot tell
    the written two-argument form from them after parsing."""
    for i, (t, after) in enumerate(itertools.pairwise(tokens)):
        if t.text.upper() != "LOG" or after.token_type.name != "L_PAREN":
            continue
        depth = 0
        for u in tokens[i + 1 :]:
            depth += {"L_PAREN": 1, "R_PAREN": -1}.get(u.token_type.name, 0)
            if depth == 0:
                break
            if depth == 1 and u.token_type.name == "COMMA":
                raise SqlUnsupported(
                    "a two-argument LOG(base, x) is not read in Spark SQL: Spark takes the "
                    "base first and computes log(x) / log(base), where log10(x) is its own "
                    f"function, and SQLGlot gives both the same node (#{ISSUE})",
                    hint="write log10(x), log2(x) or ln(x)",
                    issue=ISSUE,
                    construct="function log",
                )


#: The bits of an integer literal's type suffix: `128Y` is a TINYINT.
_SUFFIX_BITS = {"Y": 8, "S": 16, "L": 64}


def _check_literal_ranges(query: str, tokens: Sequence[Any]) -> None:
    """Refuse a numeric literal Spark rejects as it parses the query (#4667;
    the golden file `literals.sql.out`), which SQLGlot reads: a suffixed
    integer past its type (`128Y`, INVALID_NUMERIC_LITERAL_RANGE, where
    SQLGlot reads `CAST(128 AS TINYINT)`), a double past its range (`1E309`),
    and a decimal of more than 38 digits
    (DECIMAL_PRECISION_EXCEEDS_MAX_PRECISION)."""
    for i, t in enumerate(tokens):
        if t.token_type.name != "NUMBER":
            continue
        text, after = t.text, tokens[i + 1 : i + 3]
        suffix = after[1].text.upper() if len(after) == 2 else ""
        if after and after[0].token_type.name == "DCOLON" and query[t.end + 1 : t.end + 2] != ":":
            neg = i > 0 and tokens[i - 1].token_type.name == "DASH"
            bits = _SUFFIX_BITS.get(suffix)
            if bits is not None and text.isdigit() and int(text) > 2 ** (bits - 1) - (not neg):
                raise _rejected(f"{text}{suffix}", "past its type's range")
            continue
        if "e" in text.lower():
            if float(text) in (float("inf"), float("-inf")):
                raise _rejected(text, "past the range of a DOUBLE")
        elif len((whole := text.partition("."))[0].lstrip("0") + whole[2]) > 38:
            raise _rejected(text, "a decimal of more than 38 digits")


def _rejected(literal: str, why: str) -> SqlUnsupported:
    return SqlUnsupported(
        f"the literal {literal} is {why}, which Spark rejects",
        hint="write a value its type holds",
        construct="literal",
    )


def _defined_inside(table: Any, cte: Any) -> bool:
    """`table`'s name is a CTE of a WITH inside `cte`, around `table`."""
    up = table.parent
    while up is not None and up is not cte:
        w = up.args.get("with_")
        name = table.name.lower()
        if isinstance(w, sge.With) and any(c.alias.lower() == name for c in w.expressions):
            return True
        up = up.parent
    return False


def _check_natural_having_order(select: Any, keys: Sequence[Any]) -> None:
    """Refuse an ORDER BY key Spark cannot resolve over a NATURAL JOIN's
    grouped rows once a HAVING filters them: only a grouped column, an output
    alias or a position reads (the golden file
    `order-by-and-having-on-top-of-aggregate-with-join`, #4667)."""
    order = select.args.get("order")
    if not (
        order is not None
        and select.args.get("having") is not None
        and any(j.args.get("method") == "NATURAL" for j in select.args.get("joins") or ())
    ):
        return
    grouped = {k.name.lower() for k in keys if isinstance(k, sge.Column)}
    outputs = {e.alias.lower() for e in select.expressions if isinstance(e, sge.Alias)}
    for o in order.expressions:
        key = o.this
        if isinstance(key, sge.Literal) and not key.is_string:
            continue
        if isinstance(key, sge.Column) and key.name.lower() in grouped | outputs:
            continue
        raise SqlUnsupported(
            f"ORDER BY {key.sql(dialect='spark')} beside a HAVING over a NATURAL JOIN, "
            "which Spark rejects",
            hint="order by a grouped column or an output column's alias",
            construct="ORDER BY",
        )


def _width(tree: Any, query: Any, seen: tuple[Any, ...] = ()) -> int | None:
    """The number of columns `query`, a part of `tree`, gives, a set operation's
    its left side's; None where the lift can't tell. It counts a `*` only alone,
    over one relation: a table, a derived table or a CTE that hides no table."""
    while isinstance(query, sge.Subquery | sge.SetOperation):
        if query.args.get("joins"):
            return None
        query = query.this
    if not isinstance(query, sge.Select):
        return None
    if not query.is_star:
        return len(query.expressions)
    source = query.args.get("from_")
    alone = len(query.expressions) == 1 and query.expressions[0] == sge.Star()
    if source is None or not alone or query.args.get("joins") or query.args.get("laterals"):
        return None
    source = source.this
    if source.alias_column_names:
        return len(source.alias_column_names)
    if isinstance(source, sge.Subquery):
        return _width(tree, source, seen)
    schema = parse_schemas().get(source.name)
    ctes = [c for c in tree.find_all(sge.CTE) if c.alias == source.name]
    if not ctes:
        return None if schema is None else len(schema)
    if schema is not None or len(ctes) > 1 or any(c is ctes[0] for c in seen):
        return None
    return len(ctes[0].alias_column_names) or _width(tree, ctes[0].this, (*seen, ctes[0]))


def _filters(node: Any) -> bool:
    """Whether the predicate `node`, or its negation, stands in a WHERE under AND
    and OR only: the row is kept if the whole is TRUE, which FALSE in place of
    NULL does not change there."""
    up = node.parent
    while isinstance(up, sge.Paren):
        up = up.parent
    if isinstance(up, sge.Not):
        up = up.parent
    while isinstance(up, sge.Paren | sge.And | sge.Or):
        up = up.parent
    return isinstance(up, sge.Where)


def _check_subqueries(tree: Any) -> Any:
    """Read a subquery where it is a relation: a derived table, or an operand of a
    set operation (spark-derived-table); as a scalar (spark-scalar-subquery);
    and in `[NOT] IN` and `[NOT] EXISTS` in WHERE, under AND and OR. Elsewhere
    Spark's `IN` gives FALSE for NULL, and `EXISTS` beside an aggregate of no rows
    NULL (spark-in-subquery): refused. Refuse what Spark rejects: a column list of
    another length than the query's columns (ASSIGNMENT_ARITY_MISMATCH), of a
    derived table or a CTE."""
    relations = sge.From | sge.Join | sge.SetOperation | sge.Subquery | sge.CTE
    for join in tree.find_all(sge.Join):
        on = join.args.get("on")
        for node in on.walk() if on is not None else ():
            clock = isinstance(node, sge.CurrentDate | sge.CurrentTimestamp)
            if clock or (isinstance(node, sge.Anonymous) and node.name.lower() == "now"):
                raise SqlUnsupported(
                    f"{node.sql(dialect='spark')} in a join's condition is not read in "
                    "Spark SQL yet",
                    hint="compare with it in WHERE, or in a CTE that the join reads",
                    issue=ISSUE,
                    construct="JOIN",
                )
    for node in tree.find_all(sge.In, sge.Exists):
        query = node.args.get("query")
        if isinstance(node, sge.In) and query is None:
            continue
        if isinstance(query, sge.Subquery) and isinstance(query.this, sge.Subquery):
            raise SqlUnsupported(
                f"IN ({query.this.sql(dialect='spark')}): Spark reads doubled parentheses as a "
                "list of one scalar subquery, which raises for several rows and is NULL for none",
                hint="write IN (SELECT …) with one pair of parentheses",
                construct="IN SUBQUERY",
            )
        if not _filters(node):
            what, why = (
                ("IN", "for some rows Spark gives FALSE there, where SQL gives NULL (SP-12)")
                if isinstance(node, sge.In)
                else ("EXISTS", "beside an aggregate of no rows Spark gives NULL for it")
            )
            raise SqlUnsupported(
                f"{what} of a subquery is read in Spark SQL only in WHERE, under AND and OR: {why}",
                hint="filter by it in WHERE, or join the subquery's distinct keys",
                construct=f"{what} SUBQUERY",
            )
    for node in tree.find_all(sge.Subquery):
        relation = isinstance(node.parent, relations) and node.arg_key in ("this", "expression")
        if not relation and isinstance(node.find_ancestor(sge.Join, sge.Select), sge.Join):
            raise SqlUnsupported(
                f"the subquery ({node.this.sql(dialect='spark')}) in a join's condition is not "
                "read in Spark SQL yet",
                hint="join its query, as a CTE or in FROM, or filter by it in WHERE",
                issue=ISSUE,
                construct="SUBQUERY",
            )
        if relation and not isinstance(node.this, sge.Query):
            raise SqlUnsupported(
                "a join in parentheses is not read in Spark SQL yet; write the joins "
                "without them, or the inner one as a CTE",
                issue=ISSUE,
                construct="JOIN",
            )
        if any(j.text("kind") == "CROSS" for j in node.args.get("joins") or ()):
            raise SqlUnsupported(
                "a comma or a CROSS JOIN in parentheses that start with a query: SQLGlot "
                "reads both alike, and Spark rejects the comma",
                hint="write JOIN … ON true, or the inner join as a CTE",
                construct="JOIN",
            )
    for node in tree.find_all(sge.Subquery, sge.CTE):
        listed, width = node.alias_column_names, _width(tree, node.this)
        if not listed:
            continue
        if width is None:
            raise SqlUnsupported(
                f"{node.alias}({', '.join(listed)}) names the columns of a query with a `*` or "
                "of a join, which the lift can't count, and Spark rejects a list of another length",
                hint="write the query's columns out",
                issue=ISSUE,
                construct="TABLE ALIAS",
            )
        if len(listed) != width:
            raise SqlUnsupported(
                f"{node.alias}({', '.join(listed)}) names {len(listed)} columns of a query "
                f"of {width}, which Spark rejects",
                hint="name every column of the query, or none",
                construct="TABLE ALIAS",
            )
    return tree


def _check_spark_rejects(tree: Any) -> Any:
    """Refuse text Spark rejects when it analyses the query, which the shared
    rule reads (#4667):

    - `IN ()` with no values (INVALID_SQL_SYNTAX.EMPTY_IN_PREDICATE);
    - `* EXCEPT (…) REPLACE (…)` or `RENAME (…)` (PARSE_SYNTAX_ERROR);
    - `BETWEEN ASYMMETRIC`, and a predicate on another without parentheses,
      `a IN (1) IS NULL` (PARSE_SYNTAX_ERROR). SQLGlot puts parentheses of its
      own around a negated one, `a NOT IN (1) IS NULL`, and one before `=`,
      which are read;
    - `USING KEY` on a CTE (PARSE_SYNTAX_ERROR);
    - a CTE that reads a CTE defined after it in the same WITH
      (TABLE_OR_VIEW_NOT_FOUND: Spark binds every CTE, read or not), unless
      an input table has that name, which the CTE then reads;
    - `SELECT *` grouped by a position (STAR_GROUP_BY_POS);
    - a GROUP BY key, or `GROUP BY ALL`, over an output alias whose expression
      reads another output alias (LATERAL_COLUMN_ALIAS_IN_GROUP_BY). A name
      an input table has as a column is that column: Spark resolves it first;
    - after a NATURAL JOIN, an ORDER BY beside a HAVING whose key is not a
      grouped column or an output (UNRESOLVED_COLUMN or
      UNSUPPORTED_EXPR_FOR_OPERATOR: an aggregate or a key's expression, which
      Spark reads without the HAVING);
    - `GROUP BY ALL` where an input column or an output alias is named `all`:
      Spark groups by that column; where the names can't be read, the
      refusal waits on #3499 (MISSING_AGGREGATION in the
      golden file `column-resolution-aggregate`)."""
    schemas = parse_schemas()
    tables = {name.lower() for name in schemas}
    for node in tree.find_all(sge.In):
        if not (node.expressions or node.args.get("query") or node.args.get("unnest")):
            raise SqlUnsupported(
                "IN () with no values, which Spark rejects",
                hint="write at least one value, or drop the predicate",
                construct="IN",
            )
    for node in tree.find_all(sge.Is, sge.In, sge.Between):
        if isinstance(node, sge.Between) and node.args.get("symmetric") is False:
            raise SqlUnsupported(
                "BETWEEN ASYMMETRIC, which Spark rejects",
                hint="drop ASYMMETRIC: BETWEEN means the same",
                construct="BETWEEN",
            )
        if type(node.this).__name__ in LOOSE:
            raise SqlUnsupported(
                f"{node.sql(dialect='spark')}: a predicate on another without parentheses, "
                "which Spark rejects",
                hint="write the inner predicate in parentheses",
                construct="PREDICATE",
            )
    for star in tree.find_all(sge.Star):
        if star.args.get("replace") or star.args.get("rename"):
            raise SqlUnsupported(
                "* EXCEPT (…) with a REPLACE or RENAME after it, which Spark rejects",
                hint="name the columns",
                construct="* REPLACE",
            )
    for with_ in tree.find_all(sge.With):
        names = [c.alias.lower() for c in with_.expressions]
        for i, cte in enumerate(with_.expressions):
            if cte.args.get("key_expressions"):
                raise SqlUnsupported(
                    f"USING KEY on the CTE {cte.alias}, which Spark rejects",
                    hint="drop it",
                    construct="WITH",
                )
            later = set(names[i + 1 :]) - set(names[: i + 1]) - tables
            read = next(
                (
                    t.name
                    for t in cte.this.find_all(sge.Table)
                    if t.name.lower() in later and not _defined_inside(t, cte)
                ),
                None,
            )
            if read is not None:
                raise SqlUnsupported(
                    f"the CTE {cte.alias} reads {read}, which the WITH defines after it, "
                    "which Spark rejects",
                    hint=f"define {read} before {cte.alias}",
                    construct="WITH",
                )
    for select in tree.find_all(sge.Select):
        group = select.args.get("group")
        if group is None:
            continue
        keys = group.expressions
        _check_natural_having_order(select, keys)
        if select.is_star and any(isinstance(k, sge.Literal) and not k.is_string for k in keys):
            raise SqlUnsupported(
                "SELECT * grouped by a position, which Spark rejects",
                hint="group by the columns' names",
                construct="GROUP BY",
            )
        inputs = input_names(tree, select)
        read = {t.name.lower() for t in select.find_all(sge.Table)}
        columns = inputs or {
            str(c).lower()
            for name, schema in schemas.items()
            if name.lower() in read
            for c in schema
        }
        seen: set[str] = set()
        lateral: set[str] = set()
        for e in select.expressions:
            if isinstance(e, sge.Alias):
                if any(
                    not c.table and c.name.lower() in seen - columns
                    for c in e.this.find_all(sge.Column)
                ):
                    lateral.add(e.alias)
                seen.add(e.alias.lower())
        if group.args.get("all"):
            if "all" in seen | (inputs or set()):
                raise SqlUnsupported(
                    "GROUP BY ALL where a column or an output alias is named all, "
                    "which Spark reads as that column",
                    hint="list the grouping keys, or rename the column",
                    construct="GROUP BY",
                )
            if inputs is None:
                raise SqlUnsupported(
                    "GROUP BY ALL over a source whose column names the lift can't read, "
                    "one of which Spark would group by if it were named all",
                    issue=ISSUE,
                    construct="GROUP BY",
                )
        grouped = {k.name for k in keys if isinstance(k, sge.Column) and not k.table}
        if lateral and (group.args.get("all") or grouped & lateral):
            raise SqlUnsupported(
                f"GROUP BY over {sorted(lateral)[0]}, an alias that reads another alias of "
                "the same SELECT, which Spark rejects",
                hint="write the alias's expression over the input columns",
                construct="GROUP BY",
            )
    return tree


def _plain(t: Any) -> bool:
    """`INT`, `BIGINT`, booleans and strings (and NULL). A narrower integer is
    refused: the lift types an integer literal beside one as DuckDB does
    (`TINYINT + 100` overflows at 127), where Spark widens the literal
    (spark-literal-types)."""
    return t.is_int32() or t.is_int64() or t.is_boolean() or t.is_string() or t.is_null()


#: The constructs that read or give a `DOUBLE`: the generated table's
#: arithmetic, `sum` and `avg`, a double literal (`1e0`, spark-literal-types)
#: and a column; `CAST` and the aggregates have their own signatures in
#: `values`. The comparisons, `min`, `max`, `count` and the keys of `GROUP BY`,
#: `DISTINCT` and the set operations (a join's are its `=`) are the reference's:
#: NaN equals NaN and is the largest double, and `-0.0` equals `0.0`, at a key
#: too (spark-nan-equality, spark-nan-order, spark-zero-order), the elementary
#: functions and `power` (spark-math-domain), and `sign` (spark-sign). `CASE`, `IF`
#: and `COALESCE` evaluate only the arm they take, as the reference does, an integer
#: arm widened to a double (spark-exec-evaluation-order, spark-implicit-casts), and
#: `-x` flips the sign, of `0.0` and of NaN too, one NaN to the reference
#: (spark-negated-nan-literal). `IS [NOT] NULL` reads a double as any value
#: (spark-is-null); `COALESCE` is read as its `CASE` (`_lazy_coalesce`). The
#: others wait for #3499's slices: the other casts, `IN` and the choices.
DOUBLES = frozenset(
    {
        *("Column", "Paren", "Alias", "Literal", "Add", "Sub", "Mul", "Div", "Mod", "Neg"),
        *("EQ", "NEQ", "NullSafeEQ", "NullSafeNEQ", "LT", "LTE", "GT", "GTE", "Between"),
        *("Avg", "Sum", "Min", "Max", "Count"),
        *("Group", "Distinct", "Union", "Intersect", "Except"),
        *("Case", "If", "Coalesce", "Is", "Not"),
        *ELEMENTARY,
        *("Pow", "Sign"),
    }
)

#: The constructs that read a `DATE`, a `TIMESTAMP` or a `TIMESTAMP_NTZ` and
#: give it back or compare it (spark-temporal-order): a column, the
#: comparisons, the keys, `min`, `max` and `count`, and the choices. `values` has
#: the casts and the constants (spark-temporal-literals); arithmetic waits for
#: #3499's slices. A scalar subquery is one the query writes or a read of the clock
#: (`Surface.context`).
TEMPORAL = frozenset(
    {
        *("Column", "Paren", "Alias", "Is", "Not"),
        *("EQ", "NEQ", "NullSafeEQ", "NullSafeNEQ", "LT", "LTE", "GT", "GTE", "In", "Between"),
        *("Min", "Max", "Count"),
        *("Group", "Distinct", "Union", "Intersect", "Except"),
        *("Case", "If", "Coalesce", "Subquery"),
    }
)

#: The comparisons, whose decimal operands Spark brings to a common type
#: (spark-decimal-compare-scale), and the set operations, whose columns it brings
#: to one.
COMPARISONS = frozenset(
    {"EQ", "NEQ", "NullSafeEQ", "NullSafeNEQ", "LT", "LTE", "GT", "GTE", "In", "Between"}
)
SET_OPERATIONS = frozenset({"Union", "Intersect", "Except"})

#: The constructs that read or give a `DECIMAL`, beside `COMPARISONS` and
#: `SET_OPERATIONS`: a column, a literal (Spark's type, `_spark_number`), the
#: arithmetic `_arithmetic` types as Spark does, negation, `CAST`, the
#: aggregates (`sum` and `avg` with their partial sums, `_partial_sums`) and the
#: keys of `GROUP BY` and `DISTINCT`, which compare values of one type. `/`
#: waits for the reference's decimal quotient (#27); `CASE`, `COALESCE`, `abs`
#: and the other functions for #3499's slices.
DECIMALS = frozenset(
    {
        *("Column", "Paren", "Alias", "Literal", "Add", "Sub", "Mul", "Mod", "Neg", "Cast"),
        *("Sum", "Min", "Max", "Count", "Group", "Distinct"),
    }
)

#: The widest decimal Spark negates exactly: past 34 significant digits `-x`
#: rounds half to even (SP-1, spark-decimal-negate).
NEGATE_PRECISION = 34

#: The digits of Spark's integer types as decimals, by byte width
#: (`DecimalType.forType`): an `INT` is a `DECIMAL(10, 0)`, a `BIGINT` a
#: `DECIMAL(20, 0)` (spark-decimal-int-literal-digits).
_INT_DIGITS = {1: 3, 2: 5, 4: 10, 8: 20}

type Digits = tuple[int, int]


def _decimal_cast(source: Any, target: Any) -> bool:
    """`CAST(x AS DECIMAL(p, s))` of a decimal or an integer that keeps the
    scale or widens it: Spark gives the value, and raises (ANSI) where it
    doesn't fit, as the portable semantics does (spark-cast-decimal). A narrower scale
    rounds, which waits for #322."""
    if not target.is_decimal():
        return False
    return source.is_integer() or (source.is_decimal() and target.scale >= source.scale)


def _type_digits(t: Any) -> Digits | None:
    """`(precision, scale)` of a decimal, or of an integer type as Spark
    widens it beside a decimal; None for any other type."""
    if t.is_decimal():
        return t.precision, t.scale
    if t.is_integer():
        return _INT_DIGITS[t.nbytes], 0
    return None


def _digits(e: E) -> Digits | None:
    """`_type_digits` of `e`, but an integer literal at its own digits
    (`spark.sql.legacy.literal.pickMinimumPrecision`,
    spark-decimal-int-literal-digits): `100` is a `DECIMAL(3, 0)`."""
    if e.literal and e.constant and e.type.is_integer():
        return max(len(str(abs(e.value))), 1), 0
    return _type_digits(e.type)


def _model_digits(e: E) -> Digits:
    """`(precision, scale)` the portable semantics gives a decimal or integer operand
    (`Parse.decType?`): an integer column at 19 digits, a literal at its own."""
    if e.type.is_integer() and not (e.literal and e.constant):
        return 19, 0
    d = _digits(e)
    assert d is not None
    return d


def operand_checked(ds: Sequence[Digits]) -> bool:
    """Whether the portable semantics checks an operand of `+` or `-` of the decimal types
    `ds` on its own (D56): `Parse.decimalCall` checks each operand whose value
    at the larger scale `s` can have more than 38 digits, `38 < pᵢ + (s − sᵢ)`,
    at `DECIMAL(38, s)`, and raises where Spark, which adds exactly, gives the
    sum (ruling 397 A2). `ds` are the portable profile's types (`_model_digits`)."""
    s = max(r for _, r in ds)
    return any(q + s - r > _decimals.MAX_DIGITS for q, r in ds)


def _common_fits(types: Sequence[Any]) -> bool:
    """Whether Spark compares decimals and integers of `types` exactly: their
    common type, the most integer digits and the largest scale, has at most 38
    digits. Past that Spark cuts the scale and rounds the operand of the larger
    one (spark-decimal-compare-scale). An integer literal counts its type's
    digits here, at least as many as Spark counts."""
    found = [_type_digits(t) for t in types if not t.is_null()]
    ds = [d for d in found if d is not None]
    if not ds or len(ds) < len(found):
        return False
    return max(p - s for p, s in ds) + max(s for _, s in ds) <= _decimals.MAX_DIGITS


def _decimal_values(construct: str, operands: Sequence[Any], result: Any) -> bool:
    """`values` where a decimal is an operand or the result: the constructs of
    `DECIMALS`, `sum` and `avg` (their partial sums, `_partial_sums`), negation up to
    `NEGATE_PRECISION`, a `CAST` that keeps or widens the scale
    (`_decimal_cast`), and comparisons and set operations whose common type
    fits (`_common_fits`); a set operation of decimals only."""
    if construct == "Cast":
        return all(_decimal_cast(t, result) for t in operands)
    if construct in ("Sum", "Avg"):
        return all(t.is_decimal() for t in operands)
    if construct == "Neg":
        return all(t.precision <= NEGATE_PRECISION for t in [*operands, result])
    if construct in COMPARISONS:
        return _common_fits(operands)
    if construct in SET_OPERATIONS:
        return all(t.is_decimal() for t in operands) and _common_fits(operands)
    return construct in DECIMALS


def _zoned(t: Any) -> bool | None:
    """Whether the timestamp `t` has a time zone; False for a date, None for others."""
    if t.is_timestamp():
        return t.timezone is not None
    return False if t.is_date() else None


def values(construct: str, operands: Sequence[Any], result: Any) -> bool:
    """The signatures the lift reads Spark's SQL at: values of plain types
    (`_plain`), doubles in the constructs of `DOUBLES` only, and dates and
    timestamps in those of `TEMPORAL`. The generated
    table's `CAST(DOUBLE AS BIGINT)` and `CAST(BIGINT AS DOUBLE)`, `sum` of a
    `DOUBLE`, and `avg` of a `DOUBLE` or an integer (ruling 304); `sum` of an
    integer, `BIGINT` as Spark types it, with the partial sums that raise in
    Spark (`_partial_sums`, spark-sum-int). Decimals as `_decimal_values` reads
    them. An aggregate over a window (its construct ends in `OVER`) only as
    `WINDOW_AGGREGATES` lists it, then as its plain construct."""
    if construct.endswith(OVER):
        construct = construct.removesuffix(OVER)
        found = WINDOW_AGGREGATES.get(construct)
        if found is None or not all(map(found[1], operands)):
            return False
    types = [*operands, result]
    if construct in ("Except", "Intersect") and all(t.is_null() for t in types):
        return False  # Spark matches no two NULLs without a type (spark-void-equality)
    if any(t.is_decimal() for t in types) and not any(t.is_float64() for t in types):
        return _decimal_values(construct, operands, result)
    if construct == "Cast":
        # Between integers, ANSI's `CAST` raises where the value doesn't fit, as
        # the reference's does (spark-cast-int-narrow); a string is a constant
        # `_cast` folded as Spark parses it, and NULL is NULL.
        if result.is_integer() and all(
            t.is_integer() or t.is_string() or t.is_null() for t in operands
        ):
            return True
        if result.is_date() or result.is_timestamp():
            # Between dates and timestamps without a zone, and a constant's text
            # (`_cast`); one with a zone only from its own type or such a text.
            return all(
                t.is_null() or t.is_string() or _zoned(t) == _zoned(result)
                for t in operands
                if not (t.is_date() and not _zoned(result))
            )
        if result.is_float64():
            # The generated table's `CAST(BIGINT AS DOUBLE)` (spark-bigint-to-double)
            return all(t.is_int64() for t in operands)
        return result.is_int64() and all(t.is_float64() for t in operands)
    if any(_narrow(t) for t in types):
        return construct in NARROW
    if construct == "Sum":
        return all(t.is_float64() or t.is_integer() for t in operands)
    if construct == "Avg":
        return all(t.is_float64() or t.is_integer() for t in operands)
    if any(t.is_float64() for t in types):
        return construct in DOUBLES
    if any(t.is_date() or t.is_timestamp() for t in types):
        # A string beside one is a constant that `_temporal_literals` read as one
        # (spark-temporal-literals); no other construct converts it here.
        return construct in TEMPORAL and (
            construct in COMPARISONS or not any(t.is_string() for t in types)
        )
    return _plain(result)


def _spark_number(text: str, negative: bool = False) -> E:
    """A number literal as Spark types it: as DuckDB does (`_number`), but a
    decimal at the digits of its unscaled value, at least its scale
    (`Literal(BigDecimal)`): `0.5` is a `DECIMAL(1, 1)`, `1.50` a
    `DECIMAL(3, 2)`, where DuckDB counts the written digits."""
    if re.fullmatch(r"\d*\.\d*", text) and text != ".":
        # By its unscaled digits, not the written ones: `0.` and 38 digits
        # is a DECIMAL(38, 38), where `_number` counts 39 and reads a DOUBLE
        # (#4351, L20).
        v = Decimal(("-" if negative else "") + text)
        _, digits, exp = v.as_tuple()
        scale = -int(exp)  # a finite literal's exponent is an int
        p = max(len(digits), scale)
        if p <= 38:
            t = _decimal(p, scale)
            return E(literal(v, t), t, v)
    return _number(text, negative)


def _literal(lf: Any, node: sge.Literal, sub: Any, scope: Any) -> E:
    """A literal, a number at Spark's type (`_spark_number`)."""
    if node.is_string:
        return SHARED[sge.Literal](lf, node, sub, scope)
    return _spark_number(node.this)


def _negation(lf: Any, node: sge.Neg, sub: Any, scope: Any) -> E:
    """`-x`, a number literal at Spark's type (`_spark_number`)."""
    if isinstance(node.this, sge.Literal) and not node.this.is_string:
        return _spark_number(node.this.this, negative=True)
    return SHARED[sge.Neg](lf, node, sub, scope)


#: The decimal arithmetic `_arithmetic` reads, by SQLGlot node class.
_DECIMAL_ARITHMETIC: dict[type, str] = {
    sge.Add: "add",
    sge.Sub: "subtract",
    sge.Mul: "multiply",
    sge.Mod: "modulus",
}


def _result_digits(name: str, a: Digits, b: Digits) -> Digits | None:
    """Spark's type of `a + b`, `a - b`, `a * b` (Hive's, `DecimalPrecision`:
    the portable profile's, `_decimals.add` and `_decimals.mul` before their cap) and
    `a % b` (the portable profile's, `mod_digits`; spark-decimal-modulus). Past 38
    digits Spark keeps 38 and cuts the scale to `max(38 - integer digits,
    min(s, 6))` (`allowPrecisionLoss`, spark-decimal-arith): a scale of at most
    6 stays, the portable profile's capped type; a larger one rounds, and is None."""
    (p1, s1), (p2, s2) = a, b
    if name == "modulus":
        return mod_digits(a, b)
    if name == "multiply":
        p, s = p1 + p2 + 1, s1 + s2
    else:
        s = max(s1, s2)
        p = max(p1 - s1, p2 - s2) + s + 1
    if p <= _decimals.MAX_DIGITS:
        return p, s
    return (_decimals.MAX_DIGITS, s) if s <= 6 else None


def _arithmetic(lf: Any, node: sge.Expression, sub: Any, scope: Any) -> E:
    """`+`, `-`, `*` and `%` with a decimal operand, typed as Spark types them
    (`_result_digits`), an integer as Spark widens it (`_digits`): the
    portable profile's exact value at that type, raising past its precision, as Spark
    does under ANSI (spark-decimal-arith, spark-decimal-modulus). Refused where
    Spark rounds the result, and where an operand of `+` or `-` at the larger
    scale can have more than 38 digits, which the portable semantics checks on its own
    (D56, `operand_checked`) and Spark doesn't. Other operands go to the shared
    rule (ruling 397)."""
    sub = read_once(sub)
    a, b = sub(node.this), sub(node.expression)
    ts = (a.type, b.type)
    if not any(t.is_decimal() for t in ts) or any(t.is_floating() for t in ts):
        return SHARED[type(node)](lf, node, sub, scope)
    name = _DECIMAL_ARITHMETIC[type(node)]
    # NULL is the other operand's type.
    a, b = (lf.to(x, y.type) if x.type.is_null() else x for x, y in ((a, b), (b, a)))
    da, db = _digits(a), _digits(b)
    if da is None or db is None:
        return SHARED[type(node)](lf, node, sub, scope)
    shown = node.sql("spark")
    out = _result_digits(name, da, db)
    if out is None:
        if name == "modulus":
            raise SqlUnsupported(DECIMAL_MOD_38, construct="MODULO")
        raise SqlUnsupported(
            f"{shown} is a decimal of more than 38 digits, whose scale Spark cuts and "
            "rounds (spark-decimal-arith), which waits for the portable profile's rescale (#27)",
            hint="cast an operand to a DECIMAL with fewer digits",
            issue=27,
            construct=name.upper(),
        )
    p, s = out
    if name == "modulus" and mod_digits(*(_model_digits(x) for x in (a, b))) is None:
        # The reference counts an integer column as 19 digits, more than an `INT`'s 10.
        raise SqlUnsupported(DECIMAL_MOD_38, construct="MODULO")
    if name in ("add", "subtract") and operand_checked([_model_digits(x) for x in (a, b)]):
        raise SqlUnsupported(
            f"{shown} brings an operand to scale {s} past 38 digits, where the portable semantics "
            f"raises on the operand and Spark doesn't (D56), which the lift reads later (#{ISSUE})",
            hint="cast an operand to a DECIMAL with fewer digits",
            issue=ISSUE,
            construct=name.upper(),
        )
    t = _decimal(p, s)
    if name == "modulus":
        opts = [
            _option("on_division_by_zero", lf.profile.on_division_by_zero),
            _option("division_type", "TRUNCATE"),
        ]
    else:
        opts = _overflow(lf, t)
    return E(fn(name, [a.json, b.json], t, opts), t)


def _division(lf: Any, node: sge.Div, sub: Any, scope: Any) -> E:
    """`/`, refused with a decimal operand: Spark rounds the quotient at a scale
    of its own (spark-decimal-arith), which waits for the portable profile's decimal
    quotient (#27). Other operands go to the shared rule."""
    sub = read_once(sub)
    if any(sub(n).type.is_decimal() for n in (node.this, node.expression)):
        raise SqlUnsupported(
            f"{node.sql('spark')} divides a DECIMAL, whose quotient Spark rounds at a scale "
            "of its own, which waits for the portable profile's decimal quotient (#27)",
            hint="CAST an operand to DOUBLE to divide as doubles",
            issue=27,
            construct="DIVISION",
        )
    return SHARED[sge.Div](lf, node, sub, scope)


#: A string Spark casts to an integer (spark-cast-string): digits with a sign,
#: between whitespace, which Spark trims. Any other string raises
#: `CAST_INVALID_INPUT` under ANSI.
_SPARK_INTEGER = re.compile(r"[ \t\n]*([+-]?[0-9]+)[ \t\n]*")


#: A timestamp's text that says its instant, by an offset.
_OFFSET = re.compile(
    r"\s*\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?P<second>:\d{2}(?:\.\d+)?)?"
    r"(?:Z|[+-](?P<h>\d{2})(?::?(?P<m>\d{2}))?(?::?(?P<s>\d{2}))?)\s*",
    re.ASCII,
)


def _check_offsets(tree: Any) -> Any:
    """Refuse a timestamp's text whose offset Spark rejects and the shared reader
    takes: after a time without seconds, past 18 hours, or with 60 minutes
    (spark-temporal-literals)."""
    beside = (*_EQUALITY, *_ORDER, sge.NullSafeEQ, sge.NullSafeNEQ, sge.Between, sge.In, sge.Cast)
    for node in tree.find_all(sge.Literal):
        if not node.is_string or not isinstance(node.parent, beside):
            continue
        if (m := _OFFSET.fullmatch(node.this)) is None:
            continue
        h, mi, sec = (int(m[g] or 0) for g in ("h", "m", "s"))
        if m["second"] is None or max(mi, sec) > 59 or (h, mi, sec) > (18, 0, 0):
            raise SqlUnsupported(
                f"the text '{node.this}' of a timestamp, which Spark rejects",
                hint="write the seconds, and an offset of at most 18:00: "
                "'2024-01-01 12:00:00+02:00'",
                construct="TIMESTAMPTZ",
            )
    return tree


def _check_temporal_text(a: E, target: sge.DataType, shown: str) -> None:
    """Refuse a string column as a date or a timestamp, which Spark parses in more
    spellings than the model, and a `TIMESTAMP` constant without an offset, which
    is an instant of the session's time zone (spark-temporal-literals). Other
    constants are read where they are written in full (`read_temporal`)."""
    if not a.constant:
        raise SqlUnsupported(
            f"{shown} parses a string column as Spark does ('2024-2-9' and '2024' are dates "
            "there), which the lift does not state",
            hint="cast a string constant, or declare the column as a date",
            issue=ISSUE,
            construct="CAST",
        )
    zoned = target.is_type(sge.DType.TIMESTAMPTZ, sge.DType.TIMESTAMPLTZ)
    if zoned and a.value is not None and not _OFFSET.fullmatch(a.value):
        raise SqlUnsupported(
            f"{shown} is an instant of the session's time zone, which the text does not say",
            hint=f"write TIMESTAMP_NTZ '{a.value}' for a time without a zone, or add an offset",
            construct="TIMESTAMPTZ",
        )


def _cast(lf: Any, node: sge.Cast, sub: Any, scope: Any) -> E:
    """`CAST` of a string to an integer, which Spark parses as its own
    (spark-cast-string), where the shared rule reads DuckDB's parsing
    (`varchar_bigint`: `'1e3'` and `'0x10'` parse, `'1.5'` rounds). A constant
    folds to Spark's value, or is refused where Spark raises; a column is
    refused. Other casts go to the shared rule."""
    sub = read_once(sub)
    a = sub(node.this)
    target = node.to
    shown = node.sql("spark")
    if a.type.is_string() and target.is_type(*sge.DataType.TEMPORAL_TYPES):
        _check_temporal_text(a, target, shown)
    if not (a.type.is_string() and target.is_type(*sge.DataType.INTEGER_TYPES)):
        e = SHARED[sge.Cast](lf, node, sub, scope)
        if e.type.is_timestamp() and e.type.scale is None:  # as `_micros` reads a column
            return dataclasses.replace(e, type=e.type.copy(scale=6))
        return e
    t = lf.surface.types.to_ibis(target).copy(nullable=True)
    if not a.constant:
        raise SqlUnsupported(
            f"{shown} parses a string column as Spark does, which differs from the "
            "portable profile's parsing ('1e3', '0x10' and '1.5' fail in Spark), and is not "
            "read in "
            f"Spark SQL yet (#{ISSUE})",
            hint="cast a string constant, or cast the column in Ibis",
            issue=ISSUE,
            construct="CAST",
        )
    if a.value is None:
        return E(literal(None, t), t, None)
    m = _SPARK_INTEGER.fullmatch(a.value)
    n = int(m[1]) if m else None
    if n is None or not -(2 ** (8 * t.nbytes - 1)) <= n < 2 ** (8 * t.nbytes - 1):
        raise SqlUnsupported(
            f"{shown} raises in Spark SQL under ANSI (CAST_INVALID_INPUT or CAST_OVERFLOW, "
            "spark-cast-string)",
            issue=ISSUE,
            construct="CAST",
        )
    return E(literal(n, t), t, n)


def _between(lf: Any, node: sge.Between, sub: Any, scope: Any) -> E:
    """`x BETWEEN lo AND hi`, which Spark compares pair by pair, each at its own type
    (spark-temporal-literals), where the shared rule brings the three to one. They
    differ for a string constant `x` between bounds of two types: beside a DATE its
    time is cut off, beside a string it is compared as text. Refused."""
    sub = read_once(sub)
    x = sub(node.this)
    if x.constant and x.type.is_string():
        saved, lf.shared = lf.shared, None  # as the shared rule reads the upper bound
        try:
            bounds = [sub(node.args[k]).type for k in ("low", "high")]
        finally:
            lf.shared = saved
        low, high = bounds
        if not (low.is_null() or high.is_null()) and _kind(low) != _kind(high):
            raise SqlUnsupported(
                f"{node.sql(dialect='spark')}: Spark compares the text with a {low} and a "
                f"{high}, each in its own way",
                hint="write the text as DATE '…' or TIMESTAMP_NTZ '…'",
                issue=ISSUE,
                construct="BETWEEN",
            )
    return SHARED[sge.Between](lf, node, sub, scope)


def _compared(lf: Any, node: sge.Binary, sub: Any, scope: Any) -> E:
    """`x <=> y`, `IS DISTINCT FROM`, `=` or `<>`, refused over two columns without a
    type, such as `NULL AS n`: as a join's condition or in a correlated `EXISTS` Spark
    matches none of their NULLs, also where its optimizer writes `<=>` for
    `x = y OR (x IS NULL AND y IS NULL)` (spark-void-equality, SP-13)."""
    sub = read_once(sub)
    if all(e.type.is_null() and not e.constant for e in (sub(node.this), sub(node.expression))):
        raise SqlUnsupported(
            f"{node.sql(dialect='spark')} compares two columns of NULLs without a type, for "
            "which Spark can give wrong rows in a join (SP-13)",
            hint="give one a type: CAST(NULL AS …)",
            construct="<=>",
        )
    return SHARED[type(node)](lf, node, sub, scope)


def _kind(t: Any) -> tuple[bool, bool | None]:
    """A type by how a string beside it is read: a date, a timestamp by its zone, or neither."""
    return t.is_date(), _zoned(t)


#: The Spark hand rules, read in place of the shared rules.
TRANSLATIONS: Mapping[type, Any] = {
    sge.Literal: _literal,
    sge.Neg: _negation,
    sge.Div: _division,
    **{c: _arithmetic for c in _DECIMAL_ARITHMETIC},
    # The elementary functions and `power`: the generated table's, in place of DuckDB's options
    **dict.fromkeys((*(getattr(sge, n) for n in ELEMENTARY), sge.Pow), generated_elementary),
    # Integers from strings (#3260)
    sge.Cast: _cast,
    sge.Between: _between,
    **dict.fromkeys((*_EQUALITY, sge.NullSafeEQ, sge.NullSafeNEQ), _compared),
}


def _decimal_measure(name: str, d: Digits) -> Digits:
    """Spark's type of `sum` and `avg` of a `DECIMAL(p, s)`: the portable profile's,
    `DECIMAL(min(38, p + 10), s)` and `DECIMAL(p + 4, s + 4)`
    (spark-decimal-arith, spark-sum-decimal). `avg` is the exact mean rounded
    half away from zero at its scale (`DecimalDivideWithOverflowCheck`), the
    portable profile's `decimalAvgs`, with the partial sums of its buffer
    (`_partial_sums`)."""
    return sum_digits(d) if name == "sum" else avg_digits(d)


def _partial_sums(name: str, t: Any) -> tuple[Any, str] | None:
    """The type Spark's `sum` or `avg` of a `t` accumulates at, where a partial
    sum past it raises by the order of the rows and the partitioning (ruling
    400), with its fact: a `BIGINT` for `sum` of any integer (spark-sum-int),
    `DECIMAL(38, s)` for `sum` of a decimal (spark-sum-decimal), and `avg`'s
    buffer, the type of `sum`, for `avg` of one (spark-decimal-arith). An `avg`
    of an integer or a double sums doubles, and a `sum` of doubles has no raise."""
    if name == "sum" and t.is_integer():
        return dt.int64, "spark-sum-int"
    if not t.is_decimal():
        return None
    if name == "sum":
        return _decimal(38, t.scale), "spark-sum-decimal"
    return _decimal(*sum_digits((t.precision, t.scale))), "spark-decimal-arith"


def coerces(source: Any, target: Any) -> bool:
    """The conversions Spark makes where the text says none that the lift
    reads: an `INT` to a `BIGINT`, and an integer to a `DOUBLE`, by type
    precedence (spark-implicit-casts), to the nearest double
    (spark-bigint-to-double); and a decimal or an integer to a decimal that
    holds it (`_wider`)."""
    widens = source.is_int32() and target.is_int64()
    # A date beside a timestamp without a zone is its midnight (spark-temporal-literals).
    widens = widens or (source.is_date() and _zoned(target) is False and target.is_timestamp())
    return widens or (source.is_integer() and target.is_float64()) or _wider(source, target)


def _wider(source: Any, target: Any) -> bool:
    """A decimal, or an integer at Spark's digits for its type (`_type_digits`),
    to a decimal with at least its integer digits and its scale: exact, as
    Spark brings values to a common type that fits 38 digits
    (spark-decimal-compare-scale)."""
    if not target.is_decimal() or (d := _type_digits(source)) is None:
        return False
    p, s = d
    return target.precision - target.scale >= p - s and target.scale >= s


def orders(t: Any) -> bool:
    """The types whose order a Spark fact states, for `<`, `min`, `max` and
    sort keys: integers, and doubles, NaN the largest and the two zeros equal
    (spark-nan-order, spark-zero-order). Decimals of one type by their value
    (spark-decimal-compare-scale). Dates by the day and timestamps by the
    microsecond, one with a time zone by its instant (spark-temporal-order).
    Strings wait for spark-string-order (#2629), booleans for a fact of their own."""
    return t.is_integer() or t.is_float64() or t.is_decimal() or t.is_date() or t.is_timestamp()


@per_install(maxsize=1)
def spark_sql() -> Surface:
    """Spark's SQL as the lift reads it, with `spark_profile` as its own
    semantics."""
    return Surface(
        "spark",
        "Spark",
        spark_profile(),
        null_ordering="nulls_are_small",
        types=SparkType,
        catalog="spark_catalog",
        db="default",
        generated={"spark": "spark", "portable": "spark-portable"},
        rules=RULES,
        syntax=SYNTAX,
        values=values,
        coerces=coerces,
        orders=orders,
        case_sensitive=True,
        where_aliases=False,
        every_column_hides=True,
        alias_names_every_column=True,
        loose=LOOSE,
        decimal_measure=_decimal_measure,
        partial_sums=_partial_sums,
        translations=TRANSLATIONS,
        issue=ISSUE,
        rewrites=(
            _ansi_cast,
            _count_of_nothing,
            _rank_arguments,
            _check_windows,
            _comparison_chain,
            _literal_sort_names,
            _lazy_coalesce,
            _check_subqueries,
            _check_spark_rejects,
            _check_offsets,
        ),
        checks=(
            _check_unary_plus,
            _check_select_list,
            _check_two_argument_log,
            _check_literal_ranges,
        ),
        # One value per query, fixed by the optimizer (spark-current-timestamp-per-query):
        # a `TIMESTAMP_LTZ` and a `DATE`.
        context={"now": dt.Timestamp(timezone="UTC", scale=6), "today": dt.date},
        zone_exit="compare a DATE with current_date(), and a TIMESTAMP with now() or a "
        "text with an offset ('2024-01-01 12:00:00+00:00')",
    )


#: What a refusal of a zoned timestamp adds in Spark's SQL (`spark-type-names`).
ZONED = (
    "on Spark the type name TIMESTAMP is the one with a local time zone, and "
    "TIMESTAMP_NTZ the one without a zone"
)


def _micros(schema: Any) -> Any:
    """`schema` with the precision of Spark's timestamps, microseconds, where a type
    leaves it out, as `TIMESTAMP` does: a constant beside a column has it."""
    bare = {c: t for c, t in schema.items() if t.is_timestamp() and t.scale is None}
    if not bare:
        return schema
    return ibis.schema({**schema, **{c: t.copy(scale=6) for c, t in bare.items()}})


def lift_spark(query: str, schemas: Mapping[str, Any], semantics: str = "spark") -> Lifted:
    """Spark's SQL `query` lifted to a plan over the Ibis schemas `schemas`
    (by table name), under the profile `semantics` names (`"spark"` or
    `"portable"`)."""
    try:
        micros = {name: _micros(schema) for name, schema in schemas.items()}
        return lift(query, micros, semantics, surface=spark_sql())
    except UnsupportedError as e:
        if e.issue == 1725:  # a timestamp with a time zone
            e.args = (f"{e}; {ZONED}",)
            e.hint = f"{e.hint}; {ZONED}" if e.hint else ZONED
        raise
