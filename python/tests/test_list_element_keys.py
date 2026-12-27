"""An element of a list as a grouping key, a join key, a sort key or a window key runs on
Polars as on DuckDB: it was a `KeyError` from inside sverify (#6259)."""

import ibis
import pyarrow as pa
import pytest

import sverify as sv

pytest.importorskip("polars")

DATA = pa.table(
    {"l": pa.array([[1, None, 3], [], None, [1, 5]], pa.list_(pa.int64())), "x": [10, 20, 30, 40]}
)
OTHER = pa.table({"l": pa.array([[1], [3], None], pa.list_(pa.int64())), "y": [1, 2, 3]})

PLANS = {
    "group by": lambda t, u: t.group_by(k=t.l[0]).agg(n=t.count()),
    "group by two keys": lambda t, u: t.group_by(k=t.l[0], x=t.x).agg(n=t.count()),
    "distinct": lambda t, u: t.select(k=t.l[0]).distinct(),
    "order by": lambda t, u: t.order_by(t.l[0], t.x).select("x"),
    "window partition": lambda t, u: t.mutate(
        r=ibis.row_number().over(group_by=t.l[0], order_by=t.x)
    ).select("x", "r"),
    "window order key": lambda t, u: t.mutate(
        r=ibis.row_number().over(order_by=[t.l[0], t.x])
    ).select("x", "r"),
    "window first value": lambda t, u: t.mutate(
        f=t.x.first().over(group_by=t.l[0], order_by=t.x)
    ).select("x", "f"),
    "join on an element": lambda t, u: t.join(u, t.l[0] == u.l[0]).select("x", "y"),
    "aggregate of an element": lambda t, u: t.aggregate(m=t.l[0].max()),
    "group by a length": lambda t, u: t.group_by(k=t.l.length()).agg(n=t.count()),
}


def _rows(engine, build):
    con = sv.connect(engine)
    con.put("t", DATA)
    con.put("u", OTHER)
    plan = build(con.table("t"), con.table("u"))
    return sorted(map(repr, sv.verify(plan).run(con, engine=engine).to_pylist()))


@pytest.mark.parametrize("name", PLANS)
def test_a_list_element_key_runs_on_polars_as_on_duckdb(name):
    assert _rows("polars", PLANS[name]) == _rows("duckdb", PLANS[name])


def _lazy(build):
    from sverify.engine import written_plan
    from sverify_polars.engine import to_lazy

    con = sv.connect("polars")
    con.put("t", DATA)
    con.put("u", OTHER)
    report = sv.verify(build(con.table("t"), con.table("u")))
    assert report.internal_plan is not None
    tables = {n: con.get(n) for n in ("t", "u")}
    return to_lazy(written_plan(report.internal_plan), tables, guards=False)


def test_a_join_on_a_list_element_has_keys_and_is_no_cross_join():
    plan = _lazy(PLANS["join on an element"])
    assert "CROSS" not in plan.explain().upper()
    assert "JOIN" in plan.explain().upper()


def test_a_left_join_on_a_list_element_keeps_its_unmatched_rows():
    rows = _rows("polars", lambda t, u: t.left_join(u, t.l[0] == u.l[0]).select("x", "y"))
    assert rows == sorted(
        map(
            repr, [{"x": 10, "y": 1}, {"x": 20, "y": None}, {"x": 30, "y": None}, {"x": 40, "y": 1}]
        )
    )


def test_a_struct_field_is_a_grouping_and_a_join_key_on_polars():
    """DuckDB refuses a struct column, so the rows are written out."""
    st = pa.array([{"a": 1}, {"a": 1}, {"a": None}, {"a": 2}], pa.struct([("a", pa.int64())]))
    con = sv.connect("polars")
    con.put("s", pa.table({"st": st, "x": [10, 20, 30, 40]}))
    con.put("v", pa.table({"st": pa.array([{"a": 1}, {"a": 2}], st.type), "y": [7, 8]}))
    s, v = con.table("s"), con.table("v")
    grouped = sv.verify(s.group_by(k=s.st["a"]).agg(n=s.count())).run(con, engine="polars")
    assert sorted(map(repr, grouped.to_pylist())) == sorted(
        map(repr, [{"k": 1, "n": 2}, {"k": None, "n": 1}, {"k": 2, "n": 1}])
    )
    joined = sv.verify(s.join(v, s.st["a"] == v.st["a"]).select("x", "y")).run(con, engine="polars")
    assert sorted(map(repr, joined.to_pylist())) == sorted(
        map(repr, [{"x": 10, "y": 7}, {"x": 20, "y": 7}, {"x": 40, "y": 8}])
    )


@pytest.mark.parametrize("how", ["inner", "left", "semi", "anti"])
def test_a_join_on_two_elements_of_one_list_runs_as_on_duckdb(how):
    """Polars names a join key after its root column: both elements are `l`."""

    def build(t, u):
        on = [t.l[0] == u.l[0], t.l[1] == u.l[1]]
        joined = t.join(u, on, how=how)
        return joined.select("x") if how in ("semi", "anti") else joined.select("x", "y")

    two = pa.table(
        {"l": pa.array([[1, None], [1, 5], [3, 3], None], pa.list_(pa.int64())), "y": [1, 2, 3, 4]}
    )

    def rows(engine):
        con = sv.connect(engine)
        con.put("t", DATA)
        con.put("u", two)
        plan = build(con.table("t"), con.table("u"))
        return sorted(map(repr, sv.verify(plan).run(con, engine=engine).to_pylist()))

    assert rows("polars") == rows("duckdb")
