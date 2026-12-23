"""DuckDB's `first`, `last` and `list` without NULLs, against the reference,
which skips NULLs (`Measure.inputs`, D78). DuckDB's own functions keep them
(duckdb-agg-keeps-nulls): the checker's plan filters them out
(`AggShimKind.nulls`, `AggShimKind.collect`), and the writer writes a measure's
filter as the aggregate's `FILTER (WHERE …)`, not as a NULL mask the function
would keep (ruling 347). Over a window the plan states the filter as
`null_handling: IGNORE_NULLS` (ruling 353), which `test_duckdb_window_first_nulls.py`
tests."""

from __future__ import annotations

import json
import re

import ibis
import pyarrow as pa
import pytest

from _oracle import reference_rows
from sverify.engine import connect, plan_json, writer_plan, written_plan
from sverify.sql import to_sql
from sverify_duckdb.dialect import DUCKDB

T = ibis.table({"k": "int64", "x": "string", "o": "int64"}, name="t")
#: Group 1: NULLs before and after the first value in `o`'s order; 2: only
#: NULLs; 3: one value among NULLs; 4: no NULL.
ROWS = [
    (1, None, 1), (1, "b", 2), (1, None, 3), (1, "c", 4), (1, None, 5),
    (2, None, 1), (2, None, 2),
    (3, None, 1), (3, "z", 2), (3, None, 3),
    (4, "p", 1), (4, "q", 2),
]  # fmt: skip
TABLES = {"t": pa.table({c: [r[i] for r in ROWS] for i, c in enumerate("kxo")})}


def lean_and_duckdb(expr: ibis.Expr) -> tuple[list, list]:
    return reference_rows(TABLES, expr, "duckdb")


@pytest.mark.parametrize(
    "build",
    [
        lambda: T.group_by("k").aggregate(f=T.x.first(order_by=T.o), l=T.x.last(order_by=T.o)),
        lambda: T.group_by("k").aggregate(
            f=T.x.first(order_by=T.o.desc()), l=T.x.last(order_by=T.o.desc())
        ),
    ],
    ids=["ascending", "descending"],
)
def test_first_and_last_skip_nulls(build) -> None:
    lean, duck = lean_and_duckdb(build())
    assert duck == lean
    got = {r[0]: r[1:] for r in duck}
    assert got[2] == (None, None)  # only NULLs: NULL, as for no values
    assert got[1] in (("b", "c"), ("c", "b"))  # never a NULL before or after


def test_one_value_among_nulls_without_an_order() -> None:
    lean, duck = lean_and_duckdb(
        T.filter(T.k == 3).group_by("k").aggregate(f=T.x.first(), l=T.x.last())
    )
    assert duck == lean == [(3, "z", "z")]


def test_no_rows_give_null() -> None:
    lean, duck = lean_and_duckdb(T.filter(T.k < 0).aggregate(f=T.x.first(order_by=T.o)))
    assert duck == lean == [(None,)]


@pytest.mark.parametrize(
    "build",
    [
        lambda: T.group_by("k").aggregate(
            f=T.x.first(order_by=T.o, where=T.o > 1), l=T.x.last(order_by=T.o, where=T.o < 5)
        ),
        lambda: T.group_by("k").aggregate(f=T.x.first(where=T.o >= 2)),
        lambda: T.group_by("k").aggregate(v=T.x.collect(order_by=T.o)),
        lambda: T.group_by("k").aggregate(v=T.x.collect(order_by=T.o, where=T.o > 1)),
    ],
    ids=["first-last-filtered", "first-filtered-unordered", "list", "list-filtered"],
)
def test_filtered_measures_and_lists_skip_nulls(build) -> None:
    """A user's filter beside the NULLs: a NULL among the rows the filter keeps
    is skipped, a value among the rows it drops is not read, and a group whose
    kept rows are all NULL gives NULL, for `list` too (ruling 330)."""
    lean, duck = lean_and_duckdb(build())
    assert duck == lean


def test_the_filter_is_written_as_filter() -> None:
    """The plan's filter reaches `first` as the aggregate's `FILTER`, on the
    argument's own column, so no engine evaluates the argument twice (ruling 347,
    #5105)."""
    con = connect("duckdb")
    plan = written_plan(plan_json(con, T.group_by("k").aggregate(f=T.x.first(order_by=T.o))))
    sql = to_sql(json.loads(writer_plan(plan, DUCKDB, stated=True)), DUCKDB)
    filters = re.findall(r"FILTER \(WHERE ([^)]*)\)", sql)
    assert filters and all(re.fullmatch(r'\w+\."m\d+" IS NOT NULL', f) for f in filters), filters


def test_no_plan_reaches_a_window_list() -> None:
    """DuckDB's `agg.list` row is proved through the grouped `FILTER` alone
    because no plan has a windowed `array_agg` (ruling 354 L1): the checker's
    parser builds none (`parseWindow`), so the window skip `null_handling: IGNORE_NULLS`
    (ruling 353) never meets a list. If it ever builds one, this fails, and the row is
    looked at again. So is `WinFn.AllowedP`, which leaves out `empty_group_aggregates`, a
    list over a frame of no values: its docstring says what to add first (ruling 513)."""
    con = connect("duckdb")
    w = ibis.window(group_by=T.k, order_by=T.o)
    plan = json.loads(plan_json(con, T.mutate(f=T.x.first().over(w))))
    # The plan's one function is the window's `first_value`.
    for ext in plan["extensions"]:
        ext["extensionFunction"]["name"] = "array_agg:any"
    with pytest.raises(Exception, match="unsupported window function: array_agg"):
        written_plan(json.dumps(plan))
