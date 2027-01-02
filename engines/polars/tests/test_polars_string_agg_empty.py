"""`string_agg` over no values on Polars (#6360): Polars's own `str.join` gives the empty string,
the portable semantics NULL. The table states it at `empty_group_aggregates`, and the checker writes
the guard into the plan (`Rel.aggShims`), grouped and over a window's frame, as for a `SUM`."""

from __future__ import annotations

from typing import Any

import ibis
import polars as pl
import pyarrow as pa
import pytest

import sverify as sv
from _oracle import reference_rows, rows_of, written
from sverify import report_json
from sverify.engine import engine_plan
from sverify_polars import engine as polars_engine

T = ibis.table({"g": "int64", "o": "int64", "s": "string", "i": "int64"}, name="t")

#: Group 1 holds only NULLs, 2 a NULL, a string and the empty string, 3 the empty string alone.
ROWS = pa.table(
    {
        "g": [1, 1, 2, 2, 2, 3],
        "o": [1, 2, 1, 2, 3, 1],
        "s": [None, None, None, "a", "", ""],
        "i": [None, None, None, 1, 2, 0],
    },
    pa.schema([("g", pa.int64()), ("o", pa.int64()), ("s", pa.string()), ("i", pa.int64())]),
)


def _over(rows: tuple[int | None, int | None]):
    w = ibis.window(group_by=T.g, order_by=T.o, rows=rows)
    return T.select("g", "o", a=T.s.group_concat(",").over(w))


QUERIES = {
    "global": T.aggregate(a=T.s.group_concat(",", order_by=[T.g, T.o])),
    "global, no rows": T.filter(T.g > 9).aggregate(a=T.s.group_concat(",")),
    "global, only NULLs": T.filter(T.g == 1).aggregate(a=T.s.group_concat(",")),
    "grouped": T.group_by("g").aggregate(a=T.s.group_concat(",", order_by=T.o)),
    "grouped, filtered": T.group_by("g").aggregate(
        a=T.s.group_concat(",", where=T.o > 2, order_by=T.o)
    ),
    "the partition": _over((None, None)),
    # The first row's frame holds no rows, and the second's a NULL.
    "the row before": _over((-1, -1)),
    "two rows before": _over((-2, -1)),
    "the row and the next": _over((0, 1)),
}


@pytest.mark.parametrize("query", QUERIES)
def test_no_values_give_null_as_the_reference_does(query: str) -> None:
    lean, got = reference_rows({"t": ROWS}, QUERIES[query], "polars")
    assert got == lean


@pytest.mark.parametrize("mode", ["streaming", "in-memory"])
@pytest.mark.parametrize("query", QUERIES)
def test_the_guard_holds_on_both_of_polars_engines(query: str, mode: Any) -> None:
    _, plan = written({"t": ROWS}, QUERIES[query])
    lean, _ = reference_rows({"t": ROWS}, QUERIES[query], "polars")
    out = polars_engine.to_lazy(plan, {"t": ROWS}).collect(engine=mode)
    assert sorted(out.rows(), key=repr) == lean


@pytest.mark.parametrize("query", ["grouped", "the row before"])
def test_the_checker_writes_the_guard_for_polars_only(query: str) -> None:
    """Polars's translation has no guard of its own: the plan's `COUNT` decides it."""
    _, plan = written({"t": ROWS}, QUERIES[query])
    assert '"ifThen"' in engine_plan(plan, "polars")
    for engine in ("duckdb", "spark"):
        assert '"ifThen"' not in engine_plan(plan, engine)
    values = pl.DataFrame({"a": [[]]}, schema={"a": pl.List(pl.String)})
    assert values.select(pl.col("a").list.join(",")).item() == ""


@pytest.mark.parametrize("query", ["grouped", "the row before"])
def test_the_portable_route_names_the_guard(query: str) -> None:
    """The report's route says that the run goes through the guard, by its theorem. Where every
    group holds a value the plan doesn't meet the option, and the route is exact."""
    route = sv.verify(QUERIES[query]).route("polars")
    assert "agg.seq's empty_group_aggregates: concat_empty_null" in route.shims, route
    assert "Rel.AllowedI.aggShims" in report_json.route_json(route)["theorems"], route
    filled = sv.verify(QUERIES["grouped"], requires={"t": [T.s.notnull()]}).route("polars")
    assert filled.shims == (), filled


@pytest.mark.parametrize("query", QUERIES)
def test_no_values_are_open_under_polars_own_semantics(query: str) -> None:
    """`verify` answers in place of a refusal. Over no values Polars may give another value than
    NULL, so a plan that may meet them isn't proved."""
    m = sv.verify(QUERIES[query], semantics="polars").meaning
    assert m is not None and m.verdict == sv.Verdict.UNPROVED, m
    assert "empty_group_aggregates" in m.open, m


@pytest.mark.parametrize("semantics", ["portable", "duckdb", "spark"])
def test_the_other_semantics_prove_it_null(semantics: str) -> None:
    empty = QUERIES["global, no rows"]
    r = sv.verify(empty.select(b=empty.a.isnull()), semantics=semantics)
    assert r.verdict == sv.Verdict.PROVED, r


def test_a_group_with_a_value_is_proved_under_polars_semantics() -> None:
    """Where every group and frame holds a value, the option is never read."""
    filled = {"t": [T.s.notnull()]}
    for query in (QUERIES["grouped"], _over((-1, 0))):
        m = sv.verify(query, semantics="polars", requires=filled).meaning
        assert m is not None and "empty_group_aggregates" not in m.open, m
        assert m.bases.get("empty_group_aggregates") == "non-empty", m


def test_a_run_under_polars_semantics_treats_it_as_a_sum() -> None:
    """A run reads every plan through the checker's guards, whatever semantics it was verified
    under, so `SUM` and `string_agg` over no values are both NULL there."""
    con = sv.connect("polars")
    con.put("t", ROWS)
    query = T.group_by("g").aggregate(n=T.i.sum(), a=T.s.group_concat(",", order_by=T.o))
    for semantics in ("portable", "polars"):
        report = sv.verify(query, semantics=semantics, on_inferred="ignore")
        out = report.run(con, engine="polars")
        assert sorted(rows_of(out))[0] == (1, None, None), semantics
