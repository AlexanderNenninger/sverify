"""A `first` or `last` over a list or a struct of doubles, or over a FLOAT in an order, may give
another member of the value's class on DuckDB: `first` of `[-0.0]` is `[0.0]`
(duckdb-first-last-ties; ruling 655, amendment F, #6996). The route is refused where the
postcondition or the plan tells the members apart, and runs where neither does. Polars and Spark
give a row's own value, so nothing is refused there."""

from __future__ import annotations

from typing import Any

import ibis
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED

T = ibis.table(
    {
        "k": "int64",
        "i": "int64",
        "x": "float64",
        "f": "float32",
        "l": "array<float64>",
        "ll": "array<array<float64>>",
        "n": "array<int64>",
        "s": "struct<a: int64, b: float64>",
    },
    name="t",
)
U = ibis.table({"k2": "int64", "y": "float64"}, name="u")
REQUIRES = {"t": [_.k.notnull(), _.i.notnull(), sv.unique("i")]}
EXACT, CANON = sv.equivalent(), sv.equivalent(zeros="canon")


def first(column: str) -> ibis.Table:
    return T.group_by("k").aggregate(v=T[column].first(order_by=T.i), n=_.count())


#: A pick DuckDB may change, by Ibis and by SQL.
OPEN = {
    "list": first("l"),
    "list of lists": first("ll"),
    "ordered FLOAT": first("f"),
    "last": T.group_by("k").aggregate(v=T.l.last(order_by=T.i)),
    "with its NULLs": T.group_by("k").aggregate(v=T.l.first(order_by=T.i, include_null=True)),
    "arg_min of a FLOAT": T.group_by("k").aggregate(v=T.f.argmin(T.i)),
}
#: One it can't: a double, and a list that holds none.
CLOSED = {"double": first("x"), "list of integers": first("n")}
#: Above an open pick, what reads it only up to its class.
CREDITED = {
    "a filter on the key": first("l").filter(_.k > 1),
    "arithmetic on another column": first("l").mutate(m=_.n.nullif(1)),
    "a sort": first("l").order_by(_.k),
    "a filter on NULL": first("l").filter(_.v.notnull()),
    "a comparison with a constant": first("f").filter(_.v > 1.5),
}


def above(pick: str, select: str, where: str = "true") -> Any:
    """SQL over an open pick `v`."""
    picks = f"SELECT k, {pick} AS v FROM t GROUP BY k"
    return sv.sql(f"SELECT {select} FROM ({picks}) AS p WHERE {where}", tables={"t": T})


#: Above an open pick, what may tell the members apart, or isn't credited (amendment G).
READ = {
    "signbit": above("first(l ORDER BY i)", "k, signbit(v[1]) AS m"),
    "a filter": above("first(f ORDER BY i)", "k", "signbit(v)"),
    "a join": first("l").join(U, _.k == U.k2),
    "an aggregate": first("l").aggregate([_.v.count().name("n")]),
    "a limit": first("l").order_by(_.k).limit(2),
    "a window": first("l").mutate(r=ibis.row_number().over(order_by=_.k)),
}


def refusal(query, engine: str, lens=None) -> str | None:
    """Why no route carries `query` to `engine`, or None where one does."""
    report = sv.verify(
        query,
        requires=REQUIRES,
        ensures=[] if lens is None else [lens],
        counterexamples=0,
    )
    route = report.route(engine)
    return route.why if route.refused else None


@pytest.mark.parametrize("name", OPEN)
def test_duckdb_is_refused_only_where_the_members_are_read(name):
    for lens in (None, CANON):
        assert refusal(OPEN[name], "duckdb", lens) is None, lens
    why = refusal(OPEN[name], "duckdb", EXACT)
    assert why is not None and "leaves open which zero or NaN" in why and "agg.first" in why


@pytest.mark.parametrize("engine", [e for e in PROFILED if e != "duckdb"])
def test_the_others_give_a_rows_own_value(engine):
    for name, query in {**OPEN, **CLOSED}.items():
        for lens in (None, CANON, EXACT):
            why = refusal(query, engine, lens)
            assert why is None or "zero or NaN" not in why, (name, lens)


@pytest.mark.parametrize("name", CLOSED)
def test_a_pick_without_an_open_member_runs_under_every_lens(name):
    for lens in (None, CANON, EXACT):
        assert refusal(CLOSED[name], "duckdb", lens) is None, lens


@pytest.mark.parametrize("name", CREDITED)
def test_what_reads_a_pick_up_to_its_class_is_credited(name):
    assert refusal(CREDITED[name], "duckdb") is None


@pytest.mark.parametrize("name", READ)
def test_a_plan_that_reads_the_member_is_refused_under_every_lens(name):
    for lens in (None, CANON, EXACT):
        why = refusal(READ[name], "duckdb", lens)
        assert why is not None and "the plan reads a list, a struct or a FLOAT" in why, lens


def test_sql_keeps_the_same_rule():
    """The lift writes `first([l])[1]`, whose element is read up to the class."""

    def sql(select: str) -> Any:
        return sv.sql(f"SELECT k, {select} AS v FROM t GROUP BY k", tables={"t": T})

    assert refusal(sql("first(l ORDER BY i)"), "duckdb") is None
    assert refusal(sql("first(l ORDER BY i)"), "duckdb", EXACT) is not None
    assert refusal(sql("first(x ORDER BY i)"), "duckdb", EXACT) is None
    assert refusal(sql("first(f)"), "duckdb", EXACT) is None
    assert refusal(sql("first(f ORDER BY i)"), "duckdb", EXACT) is not None
    assert refusal(sql("signbit(first(l ORDER BY i)[1])"), "duckdb") is not None
    # The ways out the messages name.
    for way_out in ("signbit(first(l[1] ORDER BY i))", "first(f::DOUBLE ORDER BY i)"):
        assert refusal(sql(way_out), "duckdb", EXACT) is None, way_out
    assert refusal(sql("signbit(first(f::DOUBLE ORDER BY i))"), "duckdb", EXACT) is None
    for read in ("first(f ORDER BY i)", "signbit(first(f ORDER BY i))"):
        assert "first(f::DOUBLE" in str(refusal(sql(read), "duckdb", EXACT)), read


def test_the_member_duckdb_gives():
    """The refused value: DuckDB's ordered `first` of `[-0.0]` is `[0.0]`, which no row holds."""
    import duckdb

    con = duckdb.connect()
    con.execute("CREATE TABLE t AS SELECT 1 AS i, [-0.0::DOUBLE] AS l, -0.0::DOUBLE AS x")
    got = con.execute(
        "SELECT signbit(l[1]), signbit((SELECT first(l ORDER BY i) FROM t)[1]),"
        " signbit((SELECT first(x ORDER BY i) FROM t)),"
        " signbit((SELECT first(x::FLOAT ORDER BY i) FROM t)),"
        " signbit((SELECT first(x::FLOAT::DOUBLE ORDER BY i) FROM t)) FROM t"
    ).fetchone()
    assert got == (True, False, True, False, True)


@pytest.mark.parametrize(("picked", "whole"), [("[x]", False), ("[x, x]", True), ("l", True)])
def test_the_writer_and_the_checker_take_the_same_list_apart(picked, whole):
    """`_listed` of the writer and `Epsilon.pickedExpr` of the checker: `[x]` is `x`, and a list of
    two, or one of the data, stays whole. Where the checker lets the route through, the written SQL
    picks the double itself."""
    query = f"SELECT k, any_value({picked} ORDER BY i) AS v FROM t GROUP BY k"
    report = sv.verify(
        sv.sql(query, tables={"t": T}), requires=REQUIRES, ensures=[EXACT], counterexamples=0
    )
    assert report.route("duckdb").refused == whole
    if not whole:
        assert "[first(" in " ".join(report.to_sql("duckdb").split())
