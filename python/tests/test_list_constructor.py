"""A list of computed values on Polars and Spark (#2540, ruling 372): the quantile of several
fractions, which the producer writes as `list_prepend(q1, list_prepend(q2, []))`,
against DuckDB's."""

import json
import math

import ibis
import pyarrow as pa
import pytest

from _oracle import engine_rows
from sverify.engine import connect, plan_json, put_table, run_plan, written_plan
from sverify.errors import UnsupportedError as Unsupported

T = ibis.table({"k": "string", "x": "float64", "i": "int64"}, name="t")
ROWS = pa.table(
    {
        "k": ["a", "a", "a", "a", "b", "c", "c", "d", "d"],
        "x": [4.0, 7.0, math.nan, -0.0, 1.0, None, None, math.inf, 2.0],
        "i": [1, 3, None, 10, 5, None, None, 4, 8],
    }
)


def both(target, expr) -> list[list[str]]:
    """DuckDB's rows and the engine's, each as its text, which tells `-0.0` from
    `0.0` and has NaN equal to itself."""
    return [sorted(map(repr, rows)) for rows in engine_rows({"t": ROWS}, expr, ("duckdb", target))]


def not_a_constructor(con) -> str:
    """The quantile plan with its list's tail a one-element list literal, not `[]`: a
    `list_prepend` onto a list that is not a constructor's (ruling 372, L2)."""
    plan = json.loads(written_plan(plan_json(con, T.aggregate(q=T.i.quantile([0.5, 0.9])))))

    def walk(j):
        if isinstance(j, dict):
            if "emptyList" in j.get("literal", {}):
                j["literal"] = {"list": {"values": [{"fp64": 0.5}]}}
            for v in j.values():
                walk(v)
        elif isinstance(j, list):
            for v in j:
                walk(v)

    walk(plan)
    return json.dumps(plan)


@pytest.mark.parametrize("engine", ["polars", "spark"])
@pytest.mark.parametrize("col", ["x", "i"])
def test_the_quantiles_of_several_fractions_are_duckdbs(target, col):
    """A group with no value (`c`) is NULL, not a list of NULLs."""
    duck, got = both(target, T.group_by("k").aggregate(q=T[col].quantile([0.25, 0.75])))
    assert got == duck


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_ungrouped_and_with_an_empty_input(target):
    duck, got = both(target, T.aggregate(q=T.i.quantile([0.5, 0.1, 0.9])))
    assert got == duck
    duck, got = both(target, T.filter(T.i > 100).aggregate(q=T.i.quantile([0.5, 0.9])))
    assert got == duck


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_a_list_prepend_onto_anything_but_a_constructor_stays_refused(target):
    """Only `list_prepend(a, list_prepend(b, … []))` is the constructor: a NULL list's
    prepend is not pinned by the fact, so the writer refuses any other tail."""
    con = connect()
    put_table(con, "t", ROWS)
    with pytest.raises(Unsupported, match="list_prepend"):
        run_plan(con, not_a_constructor(con), target, tie_free=False)


@pytest.mark.parametrize("engine", ["polars"])
def test_a_verified_list_of_lists_keeps_its_length(engine) -> None:
    """#5126: 0.11.0 proved these plans, took Polars's route as exact, and returned the
    count of the inner lists' items, or no row for the filter. The elements are list
    columns, a literal beside one, lists of lists, or collected lists."""
    import sverify as sv

    ints = pa.list_(pa.int64())
    t = ibis.table({"id": "int64", "a": "array<int64>", "b": "array<int64>"}, name="u")
    rows = pa.table(
        {
            "id": [1, 2, 3],
            "a": pa.array([[1, 2], None, []], ints),
            "b": pa.array([[3], [4], [None]], ints),
        }
    )
    pair = ibis.array([t.a, t.b])
    nested = ibis.array([ibis.array([t.a]), ibis.array([t.b])])
    collected = ibis.array([t.id.collect(order_by=t.id), t.id.collect(order_by=t.id)])
    two = [2, 2, 2]
    for expr, want in (
        (t.select(n=pair.length()), two),
        (t.select(n=ibis.array([t.a, ibis.array([1, 2, 3])]).length()), two),
        (t.select(n=nested.length()), two),
        (t.group_by("id").aggregate(c=collected).select(n=ibis._.c.length()), two),
        (t.filter(pair.length() == 2).select(n="id"), [1, 2, 3]),
    ):
        report = sv.verify(expr, on_inferred="ignore")
        con = sv.connect()
        con.put("u", rows)
        assert sorted(report.run(con, engine).column("n").to_pylist()) == want
