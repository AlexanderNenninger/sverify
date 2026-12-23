"""A measure's argument, and sverify's checks of it, are evaluated on the rows its
filter keeps (#5105). Each argument here raises on a row the filter rejects, and
the reference has a value: an engine evaluates a bare aggregate argument on every
row (duckdb-filter-argument, spark-filter-argument, polars-filter-argument), so the
writers mask it by the filter, and binding moves it, and each part of it, under the
filter (#5315)."""

from __future__ import annotations

from typing import Any

import ibis
import pyarrow as pa
import pytest

from _oracle import reference_rows, written
from sverify.engine import run_plan

T = ibis.table({"k": "int64", "o": "int64", "x": "int64", "y": "int64", "d": "float64"}, name="t")
KEEP = T.y != 0
MAX = 2**63 - 1
#: On the rejected rows (`y = 0`) `x // y` divides by zero, `d` fits no `BIGINT` and
#: `x + 1` leaves 64 bits. Group 3 keeps no row, and group 4 keeps a NULL first.
TABLES = {
    "t": pa.table(
        {
            "k": [1, 1, 1, 2, 2, 3, 4, 4, 4],
            "o": [1, 2, 3, 1, 2, 1, 1, 2, 3],
            "x": [10, MAX, 9, MAX, 8, MAX, None, MAX, 6],
            "y": [2, 0, 3, 0, 4, 0, 5, 0, 6],
            "d": [1.0, 1e300, 2.0, 1e300, 3.0, 1e300, None, 1e300, 4.0],
        }
    )
}


def _long(x: Any) -> Any:
    """An expression over `x` long enough that binding makes columns of its parts."""
    return ((x + 1) * 3 - 2) * 5 + 7


ARGS = {
    "divide": T.x // T.y,
    "cast": T.d.cast("int64"),
    "overflow": T.x + 1,
    "long divide": _long(T.x // T.y),
    "long cast": _long(T.d.cast("int64")),
    "long overflow": _long(T.x + 1),
}
ENGINES = ["duckdb", "polars", pytest.param("spark", marks=pytest.mark.backend("spark"))]


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("grouped", [True, False], ids=["grouped", "whole"])
@pytest.mark.parametrize("arg", ARGS)
def test_a_rejected_row_raises_nothing(request, engine, grouped: bool, arg: str) -> None:
    a = ARGS[arg]
    measures = {
        **{fn: getattr(a, fn)(where=KEEP) for fn in ("sum", "max", "count", "nunique")},
        **{fn: getattr(a, fn)(where=KEEP, order_by=T.o) for fn in ("first", "last")},
    }
    query = T.group_by("k").aggregate(**measures) if grouped else T.aggregate(**measures)
    target = request.getfixturevalue("spark") if engine == "spark" else engine
    lean, got = reference_rows(TABLES, query, target)
    assert got == lean


@pytest.mark.parametrize("engine", ENGINES)
def test_a_filtered_argument_beside_others(request, engine) -> None:
    """Measures with their own filters, and one without, over long arguments that share parts:
    each part is bound under its own measure's filter."""
    a = _long(T.x // T.y)
    query = T.group_by("k").aggregate(
        kept=a.sum(where=KEEP),
        fewer=a.sum(where=T.y > 2),
        free=_long(T.o // 2).sum(),
        same=_long(T.o // 2).max(where=KEEP),
    )
    target = request.getfixturevalue("spark") if engine == "spark" else engine
    lean, got = reference_rows(TABLES, query, target)
    assert got == lean


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("fn", ["sum", "first"])
def test_a_kept_row_still_raises(request, engine, fn: str) -> None:
    """The mask hides only the rows the filter rejects."""
    query = T.group_by("k").aggregate(v=getattr(T.x // T.y, fn)(where=T.y < 3))
    target = request.getfixturevalue("spark") if engine == "spark" else engine
    # Not through `reference_rows`, where the reference would raise first.
    con, plan = written(TABLES, query)
    with pytest.raises(Exception, match="(?i)divi(de|sion) by zero"):
        run_plan(con, plan, target)
