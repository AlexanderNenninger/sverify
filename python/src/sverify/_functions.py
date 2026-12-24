"""The function tables: one row per simple scalar function (strings, math,
bitwise), with what the SQL writer, the SQL lift and the Ibis producer make of
it (`FUNCTIONS`, #544, wave 3), and one row per aggregate, with what the SQL
lift makes of it (`AGGREGATES`, #3391).

The rows follow `docs/core-semantics.md`: a function's options are its
group's (`groups()`), each option is one of `options()`, and each profile
chooses among an option's behaviours (`choices()`). Lean's tables are the
source (D1, `core/Sverify/Core/Functions.lean` and `Options.lean`): the options,
groups and choices are read from the committed snapshot of the checker's
`--options`, and each row's area and group from its `--functions`
(`sverify._lean_tables`, #444).

Internal: not part of sverify's public API. It imports nothing of sverify's
but the snapshot's reader (`sverify._lean_tables`, which imports nothing), so
every layer can read it.
"""

from __future__ import annotations

import functools
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal

from sverify._lean_tables import export

# -- options and choices ------------------------------------------------------


@dataclass(frozen=True)
class Option:
    """A choice point: an option of Substrait's (`substrait` is its name in
    the YAML) or sverify's own (`None`), with the behaviours the core allows."""

    id: str
    substrait: str | None
    core: tuple[str, ...]
    extra: tuple[tuple[str, str], ...] = ()
    """Behaviours outside the YAML, each with the fact that records it."""


@dataclass(frozen=True)
class Choice:
    """A profile's choice for an option, Lean's `Choice`: `oneOf` the behaviours,
    `asked` (the plan's first preference among `behaviours`, `default` where it
    states none), `loose` (any of `behaviours`, the engine's own pick) or `any`
    (every behaviour the core allows)."""

    kind: Literal["oneOf", "asked", "loose", "any"]
    behaviours: tuple[str, ...] = ()
    default: tuple[str, ...] | None = None


@functools.cache
def options() -> Mapping[str, Option]:
    """Lean's options (`docs/core-semantics.md`, "The option catalogue"), by id."""
    return MappingProxyType(
        {
            o["id"]: Option(
                o["id"], o["substrait"], tuple(o["core"]), tuple(tuple(e) for e in o["extra"])
            )
            for o in export("options")["options"]
        }
    )


@functools.cache
def groups() -> Mapping[str, tuple[str, ...]]:
    """Each group's options, in the order the design lists them."""
    return MappingProxyType({g: tuple(os) for g, os in export("options")["groups"].items()})


@functools.cache
def choices() -> Mapping[str, Mapping[tuple[str | None, str], Choice]]:
    """Each profile's choice, by (group, option); a `None` group is every group's."""
    return MappingProxyType(
        {
            profile: MappingProxyType(
                {
                    (r["group"], r["option"]): Choice(
                        r["choice"]["kind"],
                        tuple(r["choice"].get("behaviours", ())),
                        tuple(r["choice"]["default"]) if "default" in r["choice"] else None,
                    )
                    for r in rows
                }
            )
            for profile, rows in export("options")["choices"].items()
        }
    )


def choice(profile: str, group: str, option: str) -> Choice:
    """`profile`'s choice for `option` in `group`: the group's own row, else
    the option's (`ProfileTable.choice?`)."""
    rows = choices()[profile]
    return rows.get((group, option)) or rows[(None, option)]


# -- functions ------------------------------------------------------------------


#: The SQL writer's kinds of results that are not booleans (`UN_KINDS`).
FixedKind = Literal["int", "float", "str", "time", "instant", "date", "tod"]
#: A function's arguments and result, as the SQL writer's kinds.
ArgKind = Literal["str", "int", "float"]
ResultKind = Literal["str", "int", "float", "bool"]


@dataclass(frozen=True)
class Fn:
    name: str
    """Substrait's name, as `Functions.lean` declares it."""
    args: tuple[ArgKind, ...] = ()
    """The kinds of its arguments where the table's rules read them."""
    result: ResultKind = "bool"
    op: str = ""
    """The SQL writer's `Un.op` or `Bin.op` ("" for none)."""
    node: Literal["Un", "Bin"] | None = None
    """`Un` or `Bin`; by default `Un` for one argument and `Bin` for two."""
    param: bool = False
    """The writer's operation carries the name in its `param` (`fmath`, `bit`)."""
    call: bool = True
    """`mkCall` makes the operation of the arguments as they are."""
    expr: bool = False
    """The writer writes `sql` of its operands (`_Writer.table_expr`)."""
    label: str = ""
    """What its error messages call it; the name by default."""
    ascii: str = ""
    """Engines agree on ASCII text only: what the guard's error calls it."""
    case: Literal["upper", "lower"] | None = None
    """Engines agree off a raise set of scalars (`_case_tables`, D51): whose."""
    sql: str | None = None
    """The SQL a dialect writes unless it spells the function its own way
    (`Dialect.spellings`) or refuses it (`EnginePlugin.refuses`), with
    `{0}`, `{1}` for the operands; without one, a dialect that has no spelling
    refuses it (`Dialect.refused`)."""
    aliases: tuple[str, ...] = ()
    """Other names `mkCall` reads."""
    lift: tuple[str, ...] = ()
    """SQLGlot's nodes that the lift reads as this function, by the area's rule."""
    ibis: tuple[str, ...] = ()
    """Ibis's operations that the producer writes as this function, by the area's rule."""

    @property
    def area(self) -> str:
        """Its area in `Functions.lean`: `core` or `strings`."""
        return _lean_row(self.name)["area"]

    @property
    def group(self) -> str:
        """Its group in `docs/core-semantics.md`, which names its options."""
        return _lean_row(self.name)["group"]

    @property
    def options(self) -> tuple[str, ...]:
        return groups()[self.group]

    @property
    def what(self) -> str:
        return self.label or self.name

    @property
    def un(self) -> bool:
        return self.node == "Un" if self.node else len(self.args) == 1


@functools.cache
def _lean_row(name: str) -> Mapping[str, Any]:
    """`Functions.lean`'s one row of `name`."""
    (row,) = (r for r in export("functions") if r["name"] == name)
    return row


def _fp(name: str, lift: str, ibis: str) -> Fn:
    # An elementary function of a double: C's `libm` on DuckDB and Polars, Java's on
    # Spark, within the ulps its `fp.elem` and `fp.log` rows state (spark-elem-rounding).
    return Fn(name, ("float",), "float", "fmath", param=True, sql=f"{name.upper()}({{0}})",
              lift=(lift,) if lift else (), ibis=(ibis,))  # fmt: skip


def _bit(name: str, ibis: str) -> Fn:
    # The count of a shift is in 0–63, bits shifted out are lost (`BitOp`). Each
    # dialect spells them (`Dialect.spellings`), unless its lowering writes one
    # (`Dialect.lowered`); a dialect with neither refuses it.
    return Fn(name, ("int", "int"), "int", "bit", param=True, ibis=(ibis,))


def _str(name: str, args: int, result: ResultKind, op: str = "", **kw: object) -> Fn:
    return Fn(name, ("str",) * args, result, op or name, **kw)  # type: ignore[arg-type]


#: The rows, in `Functions.lean`'s order within each area.
FUNCTIONS: tuple[Fn, ...] = (
    # Elementary functions of doubles (`FMath`, `core/Sverify/Core/Numeric.lean`).
    _fp("sqrt", "Sqrt", "Sqrt"),
    _fp("exp", "Exp", "Exp"),
    _fp("ln", "Ln", "Ln"),
    _fp("log10", "", "Log10"),
    _fp("log2", "", "Log2"),
    _fp("sin", "Sin", "Sin"),
    _fp("cos", "Cos", "Cos"),
    _fp("tan", "Tan", "Tan"),
    _fp("asin", "Asin", "Asin"),
    _fp("acos", "Acos", "Acos"),
    _fp("atan", "Atan", "Atan"),
    Fn("atan2", ("float", "float"), "float", "fatan2", ibis=("Atan2",), sql="ATAN2({0}, {1})"),
    # `ln x / ln b` (`Dialect.float_logb`).
    Fn("logb", ("float", "float"), "float", "flogb"),
    # Bitwise operations of 64-bit integers, in two's complement (`BitOp`).
    _bit("bitwise_and", "BitwiseAnd"),
    _bit("bitwise_or", "BitwiseOr"),
    _bit("bitwise_xor", "BitwiseXor"),
    _bit("bitwise_shift_left", "BitwiseLeftShift"),
    _bit("bitwise_shift_right", "BitwiseRightShift"),
    # Strings (`core/Sverify/Core/Text.lean`): characters are Unicode scalar values.
    # Upper and lower case map each scalar as DuckDB, Polars and Spark agree, and raise on the
    # scalars they map differently (`'ß'`, D51).
    _str("upper", 1, "str", expr=True, case="upper", sql="UPPER({0})",
         lift=("Upper",), ibis=("Uppercase",)),
    _str("lower", 1, "str", expr=True, case="lower", sql="LOWER({0})",
         lift=("Lower",), ibis=("Lowercase",)),
    _str("character_length", 1, "int", "length", expr=True, label="length",
         aliases=("char_length", "length"), ibis=("StringLength",), sql="CHAR_LENGTH({0})"),
    _str("regexp_match", 1, "int", "regex_match", call=False),
    # NULL if either is.
    _str("str_concat", 2, "str", "concat", expr=True, label="||",
         sql="({0} || {1})", lift=("DPipe",)),
    # The 1-based position of the first `t` in `s`, 0 if none, 1 for ''.
    # Snowflake's POSITION is 1 for an empty needle and NULL with a NULL
    # (Snowflake behaviour recorded privately).
    _str("strpos", 2, "int", expr=True, sql="POSITION({1} IN {0})"),
    _str("starts_with", 2, "bool", expr=True, lift=("StartsWith",),
         ibis=("StartsWith",), sql="starts_with({0}, {1})"),
    _str("ends_with", 2, "bool", expr=True, lift=("EndsWith",),
         ibis=("EndsWith",), sql="ends_with({0}, {1})"),
    _str("like", 2, "bool", call=False),
    _str("substring", 2, "str", "substr", call=False),
    _str("btrim", 2, "str", "trim", call=False),
    _str("ltrim", 2, "str", "trim", call=False),
    _str("rtrim", 2, "str", "trim", call=False),
    # Engines that reverse grapheme clusters agree on ASCII text.
    _str("reverse", 1, "str", expr=True, ascii="reverse",
         sql="REVERSE({0})", ibis=("Reverse",)),
    # The code point of the first character, 0 for ''.
    _str("ascii", 1, "int", expr=True, ascii="ascii", sql="ASCII({0})",
         lift=("Ascii",), ibis=("StringAscii",)),
    _str("replace", 1, "str", call=False),
    Fn("repeat", ("str", "int"), "str", "repeat",
       ibis=("Repeat",)),
    _str("ilike", 2, "bool", call=False),
    # The edit distance in characters.
    _str("levenshtein", 2, "int", expr=True, ascii="levenshtein",
         sql="LEVENSHTEIN({0}, {1})",
         lift=("Levenshtein",), ibis=("Levenshtein",)),
    _str("regexp_extract", 1, "str", "regex_extract", call=False),
    _str("regexp_replace", 1, "str", "regex_replace", call=False),
    # Lowercase hex of the UTF-8 bytes (#50; spark-digests).
    _str("md5", 1, "str", expr=True, sql="md5({0})", lift=("MD5",)),
    _str("sha256", 1, "str", expr=True, sql="sha256({0})"),
)  # fmt: skip

#: The reference's operations on doubles whose result tells `-0.0` from
#: `+0.0` beyond `canon` (ruling 160): `atan2` (either argument), IEEE
#: division (`BinFn.fdivIeee`, the divisor) and `power` (`BinFn.fpow`, the base
#: under a negative exponent). The reference casts no double to text. Every
#: other operation on doubles maps the two zeros into one class. An engine
#: whose read of a zero's sign can differ from the stored value (Snowflake,
#: recorded privately) admits these only refused or guarded;
#: `test_sql_snowflake.py::test_zero_sign_readers_are_refused_or_guarded`
#: checks it, one check per name.
ZERO_SIGN_READERS: tuple[str, ...] = ("atan2", "fdivIeee", "fpow")

#: The rows by name and by each alias.
BY_NAME: Mapping[str, Fn] = MappingProxyType(
    {n: f for f in FUNCTIONS for n in (f.name, *f.aliases)}
)


def area(name: str) -> tuple[Fn, ...]:
    """The rows of one area."""
    return tuple(f for f in FUNCTIONS if f.area == name)


def kinds(area_: str, un: bool) -> dict[str, FixedKind]:
    """The result kinds of an area's `Un` (or `Bin`) operations that are not
    booleans (`UN_KINDS`, `BIN_KINDS`)."""
    return {f.op: f.result for f in area(area_) if f.op and f.un == un and f.result != "bool"}


# -- aggregates -----------------------------------------------------------------


@dataclass(frozen=True)
class Agg:
    """An aggregate, by the name its measure has in a plan, with what the SQL
    lift makes of it (#3391)."""

    name: str
    """Substrait's name, or sverify's own for a function Substrait lacks."""
    lift: tuple[str, ...] = ()
    """SQLGlot's nodes that the lift reads as this aggregate."""
    ordered: bool = False
    """It takes its rows in the order of its ORDER BY (#810)."""
    holistic: bool = False
    """It needs every value of a group (#53)."""
    paired: bool = False
    """It aggregates a pair of values."""


AGGREGATES: tuple[Agg, ...] = (
    Agg("count", lift=("Count",)),
    Agg("sum", lift=("Sum",)),
    Agg("avg", lift=("Avg",)),
    # `bool_and`/`bool_or` are `min`/`max` of booleans, FALSE < TRUE, as the
    # Ibis producer writes `all()`/`any()` (#810).
    Agg("min", lift=("Min", "LogicalAnd")),
    Agg("max", lift=("Max", "LogicalOr")),
    # The variance family (#433), as the Ibis producer writes them (#54):
    # each engine's own algorithm, of doubles or of integers converted.
    Agg("variance", lift=("Variance", "VariancePop")),
    Agg("std_dev", lift=("Stddev", "StddevSamp", "StddevPop")),
    Agg("covar_samp", lift=("CovarSamp",), paired=True),
    Agg("covar_pop", lift=("CovarPop",), paired=True),
    Agg("corr", lift=("Corr",), paired=True),
    # Exact quantiles, the mode and arg_min/arg_max (#53). DuckDB's `quantile`
    # is `quantile_disc`.
    Agg("median", lift=("Median",), holistic=True),
    Agg("quantile_cont", lift=("PercentileCont",), holistic=True),
    Agg("quantile_disc", lift=("PercentileDisc", "Quantile"), holistic=True),
    Agg("mode", lift=("Mode",), holistic=True),
    Agg("arg_min", lift=("ArgMin",), holistic=True),
    Agg("arg_max", lift=("ArgMax",), holistic=True),
    # Aggregates that take their rows in an order (#810).
    Agg("string_agg", lift=("GroupConcat",), ordered=True),
    Agg("array_agg", lift=("ArrayAgg",), ordered=True),
    # `any_value`: a non-NULL value of the group, as the Ibis producer writes
    # `arbitrary()` (#1920, #319).
    Agg("first", lift=("First", "AnyValue"), ordered=True),
    Agg("last", lift=("Last",), ordered=True),
)
