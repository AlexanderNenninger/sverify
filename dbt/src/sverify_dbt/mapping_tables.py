"""dbt's table-level tests: a cap on the rows, the model's column names, and
the tests sverify has no condition for, each with its reason."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import sverify as sv

from sverify_dbt.manifest import Test

if TYPE_CHECKING:
    from sverify_dbt.mapping import Mapped


def _mapped(*args: Any, **kwargs: Any) -> Mapped:
    from sverify_dbt.mapping import Mapped  # mapping imports this module

    return Mapped(*args, **kwargs)


_TYPES = "it reads the table's types, which sverify-dbt checks as a contract"
_STAT = "aggregate_statistic"
_OTHER = "other_dataset"
_FRESH = "freshness"
TABLE_LEVEL = {
    # test: the code of its kind in `sv.DATASET_KINDS`, or why sverify has
    # no condition for it
    "at_least_one": "row_count_lower_bound",
    "not_constant": _STAT,
    "not_null_proportion": "it is an aggregate over the rows, and sverify proves no ratio of rows",
    "recency": _FRESH,
    "equal_rowcount": _OTHER,
    "fewer_rows_than": _OTHER,
    "equality": "it compares the rows of two relations",
    "cardinality_equality": "it compares the values of a column in two relations",
    "sequential_values": "it compares each row with its neighbour",
    "expect_table_row_count_to_equal_other_table": _OTHER,
    "expect_table_row_count_to_equal_other_table_times_factor": _OTHER,
    "expect_table_aggregation_to_equal_other_table": _OTHER,
    "expect_column_distinct_count_to_equal_other_table": _OTHER,
    "expect_column_values_to_be_increasing": "it compares each row with its neighbour",
    "expect_column_values_to_be_decreasing": "it compares each row with its neighbour",
    "expect_column_distinct_count_to_equal": _STAT,
    "expect_column_distinct_count_to_be_greater_than": _STAT,
    "expect_column_distinct_count_to_be_less_than": _STAT,
    "expect_column_unique_value_count_to_be_between": _STAT,
    "expect_column_proportion_of_unique_values_to_be_between": _STAT,
    "expect_column_mean_to_be_between": _STAT,
    "expect_column_median_to_be_between": _STAT,
    "expect_column_sum_to_be_between": _STAT,
    "expect_column_stdev_to_be_between": _STAT,
    "expect_column_quantile_values_to_be_between": _STAT,
    "expect_column_most_common_value_to_be_in_set": _STAT,
    "expect_column_distinct_values_to_contain_set": _STAT,
    "expect_column_values_to_be_within_n_stdevs": _STAT,
    "expect_column_values_to_be_within_n_moving_stdevs": _STAT,
    "expect_row_values_to_have_recent_data": _FRESH,
    "expect_grouped_row_values_to_have_recent_data": _FRESH,
    "expect_column_values_to_be_of_type": _TYPES,
    "expect_column_values_to_be_in_type_list": _TYPES,
    "expect_table_row_count_to_equal": "",
    "expect_table_row_count_to_be_between": "",
    "expect_table_columns_to_match_ordered_list": "",
    "expect_table_columns_to_match_set": "",
    "expect_table_columns_to_contain_set": "",
    "expect_table_columns_to_not_contain_set": "",
    "expect_table_column_count_to_equal": "",
    "expect_table_column_count_to_be_between": "",
    "expect_column_to_exist": "",
}


#: The arguments of dbt-expectations' tests of a column's text by patterns.
_PATTERN = "row_condition is_raw flags"

#: The arguments of each test sverify-dbt maps to a condition, besides `GENERIC`: those of
#: the macros of dbt, dbt-utils 0.8.6 to 1.4.1, dbt-expectations 0.10.10 and dbt_constraints
#: 1.0.10. Each is read by the mapping or doesn't change what the test checks (`is_raw`,
#: `constraint_name`). A test with another one, from a later version say, is refused (#6554).
ARGUMENTS: dict[str, frozenset[str]] = {
    kind: frozenset(names.split())
    for kind, names in {
        "not_null": "",
        "unique": "",
        "accepted_values": "values quote",
        "relationships": "to field",
        "dbt_utils.accepted_range": "min_value max_value inclusive",
        # `condition`: dbt-utils before 1.0
        "dbt_utils.expression_is_true": "expression condition",
        "dbt_utils.mutually_exclusive_ranges": "lower_bound_column upper_bound_column "
        "partition_by gaps zero_length_range_allowed",
        "dbt_utils.not_accepted_values": "values quote",
        "dbt_utils.not_empty_string": "trim_whitespace",
        "dbt_utils.unique_combination_of_columns": "combination_of_columns quote_columns",
        "dbt_constraints.primary_key": "column_names quote_columns constraint_name",
        "dbt_constraints.unique_key": "column_names quote_columns constraint_name",
        "dbt_constraints.foreign_key": "fk_column_name fk_column_names pk_table_name to "
        "pk_column_name pk_column_names field quote_columns constraint_name",
        **{
            f"dbt_expectations.{name}": args
            for name, args in {
                "expression_is_true": "expression test_condition group_by_columns row_condition",
                "expect_column_pair_values_A_to_be_greater_than_B": "column_A column_B or_equal "
                "row_condition",
                "expect_column_pair_values_to_be_equal": "column_A column_B row_condition",
                "expect_column_to_exist": "column_index transform",
                "expect_column_value_lengths_to_be_between": "min_value max_value row_condition "
                "strictly",
                "expect_column_value_lengths_to_equal": "value row_condition",
                "expect_column_values_to_be_between": "min_value max_value row_condition strictly",
                "expect_column_values_to_be_in_set": "value_set quote_values row_condition",
                "expect_column_values_to_not_be_in_set": "value_set quote_values row_condition",
                "expect_column_values_to_be_null": "row_condition",
                "expect_column_values_to_not_be_null": "row_condition",
                "expect_column_values_to_be_unique": "row_condition",
                "expect_column_values_to_match_regex": f"regex {_PATTERN}",
                "expect_column_values_to_not_match_regex": f"regex {_PATTERN}",
                "expect_column_values_to_match_regex_list": f"regex_list match_on {_PATTERN}",
                "expect_column_values_to_not_match_regex_list": f"regex_list match_on {_PATTERN}",
                "expect_column_values_to_match_like_pattern": "like_pattern row_condition",
                "expect_column_values_to_not_match_like_pattern": "like_pattern row_condition",
                "expect_column_values_to_match_like_pattern_list": "like_pattern_list match_on "
                "row_condition",
                "expect_column_values_to_not_match_like_pattern_list": "like_pattern_list "
                "match_on row_condition",
                "expect_compound_columns_to_be_unique": "column_list quote_columns ignore_row_if "
                "row_condition",
                "expect_table_column_count_to_be_between": "min_value max_value",
                "expect_table_column_count_to_equal": "value",
                "expect_table_columns_to_contain_set": "column_list transform",
                "expect_table_columns_to_match_ordered_list": "column_list transform",
                "expect_table_columns_to_match_set": "column_list transform",
                "expect_table_columns_to_not_contain_set": "column_list transform",
                "expect_table_row_count_to_be_between": "min_value max_value group_by "
                "row_condition strictly",
                "expect_table_row_count_to_equal": "value group_by row_condition",
            }.items()
        },
    }.items()
}


def refused(test: Test, kind: str) -> Mapped:
    """A test on the model as a whole, refused with its kind named."""
    why = f"{test.kind}: {sv.DATASET_KINDS[kind].refusal()}; dbt still runs it"
    return _mapped([], why, kind=kind)


def table_level(test: Test, base: str, side: str, row_filter: str | None) -> Mapped:
    """A test on the table: a cap on its rows, a test of its column names, or
    why sverify has no condition for it."""
    why = TABLE_LEVEL[base]
    if why in sv.DATASET_KINDS:
        return refused(test, why)
    if why:
        return _mapped([], f"{test.kind}: {why}; dbt still runs it")
    kw = test.kwargs
    if base.startswith("expect_table_row_count"):
        return _row_count(test, base, side, row_filter)
    if side == "requires":
        return _mapped([])  # an input's column names are no precondition
    transform = str(kw.get("transform", "upper"))
    fold = {"upper": str.upper, "lower": str.lower, "": str}.get(transform)
    if fold is None:
        return _mapped([], f"the transform {transform!r} is not upper or lower")
    listed = kw.get("column_list")
    if base.startswith("expect_table_columns") and not (
        isinstance(listed, list | tuple) and all(isinstance(c, str) for c in listed)
    ):
        # The macro maps over the argument: a string is its characters.
        return _mapped([], "its column_list is no list of column names; dbt still runs it")
    want = [fold(c) for c in _as_list(listed)]
    n_min, n_max = kw.get("min_value"), kw.get("max_value")

    def check(cols: list[str]) -> str | None:
        have = [fold(c) for c in cols]
        if base == "expect_table_columns_to_match_ordered_list":
            ok = have == want
        elif base == "expect_table_columns_to_match_set":
            ok = set(have) == set(want)
        elif base == "expect_table_columns_to_contain_set":
            ok = set(want) <= set(have)
        elif base == "expect_table_columns_to_not_contain_set":
            ok = not set(want) & set(have)
        elif base == "expect_table_column_count_to_equal":
            ok = len(cols) == kw.get("value")
        elif base == "expect_table_column_count_to_be_between":
            # dbt adds a bound only when its value is truthy, so 0 is dropped.
            ok = (not n_min or len(cols) >= n_min) and (not n_max or len(cols) <= n_max)
        else:  # expect_column_to_exist
            # The macro compares the argument as dbt passes it, quotes of a
            # `quote: true` column included, with the adapter's raw names.
            name = fold(str(kw.get("column_name") or test.column or ""))
            idx = kw.get("column_index")
            # dbt checks the position only for a truthy index, and reads one
            # below 1 as the first column.
            want_at = (int(idx) - 1 if int(idx) > 0 else 0) if idx else None
            ok = name in have and (want_at is None or have.index(name) == want_at)
        return None if ok else f"the model's columns are {', '.join(cols)}"

    return _mapped([], schema=check)


def _as_list(v: Any) -> list[Any]:
    return list(v) if isinstance(v, list | tuple) else ([] if v is None else [v])


def _row_count(test: Test, base: str, side: str, row_filter: str | None) -> Mapped:
    """`expect_table_row_count_to_equal` and `…_to_be_between` as a cap
    (`sv.max_rows`): the upper bound is what sverify proves, and what a test
    on an input lets it assume. A lower bound above 0 has no proof."""
    kw = test.kwargs
    if kw.get("group_by"):
        return _mapped([], "a row count per group has no sverify condition; dbt still runs it")
    if row_filter:
        return _mapped([], "the count of a filtered set of rows is no cap on the table")
    strict = False
    if base.endswith("equal"):
        lo = hi = kw.get("value")
    else:
        lo, hi = kw.get("min_value"), kw.get("max_value")
        strict = bool(kw.get("strictly", False))
    if hi is not None:
        # `count <= hi` is a cap of floor(hi), and `count < hi` one of ceil(hi) - 1.
        hi = math.ceil(hi) - 1 if strict else math.floor(hi)
    if hi is not None and hi < 0:
        return _mapped([], "no row count meets this upper bound: dbt's test always fails")
    if side == "requires":
        return _mapped([sv.max_rows(hi)] if hi is not None else [])
    if lo is not None and (lo > 0 or strict):
        return refused(test, "row_count_lower_bound")
    if hi is None:
        return _mapped([], "the test has no upper bound on the rows")
    return _mapped([sv.max_rows(hi)])
