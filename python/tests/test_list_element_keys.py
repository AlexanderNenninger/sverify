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
