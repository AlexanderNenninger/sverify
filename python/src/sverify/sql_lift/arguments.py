"""What the lift reads of each node SQLGlot parses (`sverify.sql_lift`), and the
refusal of the rest.

SQLGlot hangs a clause on a node as an argument, and nothing says so where the
lift doesn't look: a `LIMIT` after a query in parentheses, or a `PIVOT` on a
`VALUES`, was lost, and the plan was proved (#5329, #5376). So the arguments are
listed, and one that isn't is refused, also one that a later SQLGlot adds."""

from __future__ import annotations

import sqlglot.expressions as sge

from sverify.sql_lift.surface import SqlUnsupported, _category, _shown

#: The node types the lift accepts, by the arguments it reads or refuses itself.
_READ = {
    "this": (
        "Abs Acos AnyValue ArrayAgg Ascii Asin Atan Avg Boolean Ceil Cos DataTypeParam Day "
        "DayOfMonth DayOfWeek DayOfWeekIso DayOfYear Dayname Degrees Exists Exp First "
        "FirstValue Flatten Floor From Having Hour IgnoreNulls IsNan LastValue Length Ln "
        "LogicalAnd LogicalOr Lower MD5 Median Minute Mode Month Monthname Neg Not Ntile "
        "Paren Qualify Quarter Radians RespectNulls Reverse Second Sign Sin Sqrt Stddev "
        "StddevPop StddevSamp Sum Tan TimeToUnix Upper Var Variance VariancePop Week "
        "WeekOfYear Where Year"
    ),
    "expression this": (
        "Add And ArrayAppend ArrayContains ArrayPosition ArrayPrepend ArraySize Contains Corr "
        "CovarPop CovarSamp EQ EndsWith Extract Filter GT GTE IntDiv Is LT LTE Last Left "
        "Levenshtein Log Mul NEQ NullSafeEQ NullSafeNEQ Nullif Or PercentileCont "
        "PercentileDisc Pow Right Split StartsWith Sub"
    ),
    "": "CumeDist DenseRank Null PercentRank Rank RowNumber",
    "expressions": "Cube Grouping GroupingSets Rollup Tuple",
    "expressions value_constructor": "Array",
    "expressions this": "Anonymous AnonymousAggFunc ArrayConcat Bracket Explode Order",
    "by_name distinct expression kind limit offset on order side this with_": (
        "Except Intersect Union"
    ),
    "this unit": "DateTrunc LastDay TimestampTrunc",
    "alias this": "Alias PivotAlias",
    "coalesce expressions safe": "Concat ConcatWs",
    "count expression this": "ArgMax ArgMin",
    "count expressions this": "Max Min",
    "default offset this": "Lag Lead",
    "expression negate this": "ILike Like",
    "expression safe this": "DPipe Mod",
    "expressions ignore_nulls this": "Greatest Least",
    "action format safe this to": "TryCast",
    (
        "alias catalog changes db hints joins laterals only ordinality partition pivots "
        "rows_from sample this version when"
    ): ("Table"),
    (
        "alias columns default_on_null expressions fields group include_nulls "
        "pivot_column_naming unpivot"
    ): "Pivot",
    "alias expressions": "Values",
    "alias expressions offset": "Unnest",
    "alias joins pivots sample this with_": "Subquery",
    # A key says something in WITH RECURSIVE only, which the lift refuses.
    "alias key_expressions materialized this": "CTE",
    "alias order over partition_by spec this": "Window",
    "all expressions": "Group",
    "big_int expressions this": "Count",
    "catalog db table this": "Column",
    (
        "cluster connect distinct distribute expressions for_ from_ group having hint "
        "into joins kind laterals limit locks offset options order qualify sample sort "
        "where windows with_"
    ): ("Select"),
    "columns this": "TableAlias",
    "count direction limit_options": "Fetch",
    "cycle expressions recursive search": "With",
    "date_part_boundary expression this unit": "DateDiff",
    "day month year": "DateFromParts",
    "decimals this": "Round",
    "default ifs this": "Case",
    "delimiter part_index this": "SplitPart",
    "desc nulls_first this": "Ordered",
    "directed hint kind method nearest on pivots side this using": "Join",
    "end end_side exclude kind start start_side": "WindowSpec",
    "end is_end_exclusive start step": "GenerateSeries",
    "except_ ilike rename replace": "Star",
    "expression": "Offset",
    "expression fill_pattern is_left this": "Pad",
    "expression flag this": "RegexpLike",
    "expression group null_if_pos_overflow parameters this": "RegexpExtract",
    "expression limit_options": "Limit",
    "expression modifiers replacement single_replace this": "RegexpReplace",
    "expression options this": "RegexpFullMatch",
    "expression position this": "Trim",
    "expression replacement this": "Replace",
    "expression safe this typed": "Div",
    "expression this unit": "DateBin",
    "expressions field query this unnest": "In",
    "expressions is_null this": "Coalesce",
    "expressions kind nested this values": "DataType",
    "expressions on": "Distinct",
    "false this true": "If",
    "format this": "TimeToStr",
    "format this to": "Cast",
    "fraction_in_string this unit": "Interval",
    "high low symmetric this": "Between",
    "is_string this": "Literal",
    "length start this": "Substring",
    "length this": "SHA2",
    "occurrence position substr this": "StrPosition",
    "offset this": "NthValue",
    "percent rows with_ties": "LimitOptions",
    "quantile this": "Quantile",
    "quoted this": "Identifier",
    "scale this": "UnixToTime",
    "separator this": "GroupConcat",
    "this times": "Repeat",
    "this zone": "AtTimeZone",
}

#: The arguments the lift knows, by the node type's name.
ARGUMENTS: dict[str, frozenset[str]] = {
    name: frozenset(arguments.split())
    for arguments, names in _READ.items()
    for name in names.split()
}

#: What to say of an argument that is refused, by node type: the words it stands
#: for and the way around. Another is named by itself.
_SAID = {
    ("Group", "rollup"): ("ROLLUP after the grouping keys", "write GROUP BY ROLLUP (a)"),
    ("Group", "cube"): ("CUBE after the grouping keys", "write GROUP BY CUBE (a)"),
    ("Group", "grouping_sets"): (
        "GROUPING SETS after the grouping keys",
        "write GROUP BY GROUPING SETS ((a), ())",
    ),
    ("Group", "totals"): ("TOTALS after the grouping keys", "write GROUP BY ROLLUP (a)"),
    ("Limit", "expressions"): ("LIMIT … BY", "filter on row_number() OVER (PARTITION BY …)"),
    ("Offset", "expressions"): ("LIMIT … BY", "filter on row_number() OVER (PARTITION BY …)"),
    ("Ordered", "with_fill"): ("ORDER BY … WITH FILL", "join the rows to fill in"),
    ("Values", "pivots"): (
        "PIVOT or UNPIVOT on a VALUES",
        "put the VALUES in a CTE, and label the columns of an UNPIVOT",
    ),
    ("Pivot", "this"): ("a PIVOT statement", "write it as a SELECT"),
    ("Pivot", "using"): ("a PIVOT statement", "write it as a SELECT"),
}


_RANKING = "CumeDist DenseRank PercentRank Rank RowNumber"
_SAID |= {
    (name, argument): (
        "a ranking function with an argument or its own ORDER BY",
        "put the ORDER BY in OVER (…)",
    )
    for name in _RANKING.split()
    for argument in ("this", "expressions")
}


_IGNORED = "sverify_ignored_arguments"


def ignore_argument(node: sge.Expr, argument: str) -> None:
    """Let `check_arguments` pass `argument` of `node`, for a dialect whose engine
    computes the same without it. It stays in the tree, since its names must
    resolve and an aggregate in it still groups the query."""
    node.meta[_IGNORED] = (*node.meta.get(_IGNORED, ()), argument)


def unread_argument(node: sge.Expr) -> str | None:
    """The first argument set on `node` that the lift neither reads nor refuses
    itself; None too where the type isn't listed, for which it has no rule."""
    known = ARGUMENTS.get(type(node).__name__)
    if known is None:
        return None
    known = {*known, *node.meta.get(_IGNORED, ())}
    return next((name for name, value in node.args.items() if value and name not in known), None)


def check_arguments(tree: sge.Expr) -> None:
    """Refuse a query with an argument the lift would read past."""
    for node in tree.walk():
        argument = unread_argument(node)
        if argument is None:
            continue
        plain = argument in ("this", "expression", "expressions")
        words = "an argument" if plain else argument.strip("_").replace("_", " ").upper()
        what, hint = _SAID.get(
            (type(node).__name__, argument),
            (f"{words} in {_shown(node)}", "write the query without it"),
        )
        raise SqlUnsupported(
            f"{what} is not supported", hint=hint, construct=_category(node), sql=_shown(node)
        )
