"""The lost-clauses grid of `test_sql_lift_grid.py` through the Spark SQL lift, against live
Spark (#5329, #5331): each clause stands in each place a query can stand, and Lean's rows
and column names for the lifted plan are Spark's own.

The queries are the grid's (`sql_lift_grid.json`). A clause Spark's parser rejects gives
`both refuse` where the lift refuses it too, and `accepted` where it reads the text. What
differs from DuckDB is the lists: `sql_lift_grid_spark.json` has Spark's own `known` and
`unread` (see `test_sql_lift_grid.py` for what they mean), and
`sql_lift_grid_spark_refusals.txt` pins the lift's refusals of the queries Spark runs
(`SVERIFY_UPDATE_SNAPSHOTS=1` rewrites it). Recursive CTEs and Ibis stay out.
"""

import fnmatch
import functools
import json
from pathlib import Path

import pytest

from spark_session import put_tables
from sverify.plan_json import Unsupported
from sverify_spark.sql import lift_spark as lift
from test_sql_lift_grid import (
    CELLS,
    GRID,
    SCHEMAS,
    TABLES,
    clause_problems,
    compare,
    one_line,
    query,
    rows_of,
)

LISTS = json.loads(Path(__file__).with_name("sql_lift_grid_spark.json").read_text("utf-8"))
REFUSALS = Path(__file__).with_name("sql_lift_grid_spark_refusals.txt")
SEMANTICS = ("spark", "portable")

pytestmark = [pytest.mark.backend("spark"), pytest.mark.slow]


@functools.cache
def on_spark(q: str) -> tuple[list[str], list[str]] | str:
    """Spark's column names and rows, in its order, for `q`, or its error as text."""
    from pyspark.errors import PySparkException

    put_tables(TABLES)
    try:
        df = spark_query_frame(q)
        return list(df.columns), rows_of([tuple(r) for r in df.collect()])
    except PySparkException as e:
        return one_line(e).split(" SQLSTATE")[0]


def spark_query_frame(q: str):
    from spark_session import session

    return session().sql(q)


def outcome(sem: str, q: str, ordered: bool = False) -> tuple[str, object]:
    return compare(lift, on_spark(q), sem, q, ordered)


@pytest.mark.parametrize("sem", SEMANTICS)
@pytest.mark.parametrize("clause", GRID["clauses"])
def test_a_clause_keeps_its_rows_and_names_in_every_place(sem, clause):
    wrong, stale_lines = clause_problems(clause, lambda q, ordered: outcome(sem, q, ordered), LISTS)
    assert not wrong, f"under {sem}:\n" + "\n".join(wrong)
    assert not stale_lines, f"under {sem}: {stale_lines}"


def test_the_refusals_are_pinned(snapshot):
    lines = []
    for sem in SEMANTICS:
        for c, p in CELLS:
            q = query(c, p)
            try:
                lift(q, SCHEMAS, sem)
            except Unsupported as e:
                line = f"{sem} {c}/{p}: {one_line(e)}\n"
            except Exception as e:  # noqa: BLE001 - shown with its type: it is no refusal
                line = f"{sem} {c}/{p}: RAISED {type(e).__name__}: {one_line(e)[:200]}\n"
            else:
                continue
            # Only a refused cell needs Spark: a query it refuses too is no line.
            if not isinstance(on_spark(q), str):
                lines.append(line)
    snapshot(REFUSALS, "".join(lines))


def test_every_known_cell_names_a_cell_of_the_grid():
    cells = [f"{c}/{p}" for c, p in CELLS]
    assert {c for names in LISTS["unread"].values() for c in names} <= set(cells)
    for issue, patterns in LISTS["known"].items():
        for pattern in patterns:
            assert fnmatch.filter(cells, pattern), f"{issue}: {pattern} matches no cell"
