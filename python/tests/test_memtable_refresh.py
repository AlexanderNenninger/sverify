"""A pipeline over a table and an `ibis.memtable` refreshes incrementally with the rows of a full
run (#7047): the delta plan keeps the types of the virtual table's columns."""

import datetime as dt
from decimal import Decimal

import deltalake
import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.engine import connect, delta_plans, plan_json
from sverify.errors import RouteError
from sverify.io import DeltaSink, DeltaSource, StaticSource

#: A column's type and two values of it.
COLUMNS = {
    "string": (pa.string(), ["x", ""]),
    "date": (pa.date32(), [dt.date(2026, 1, 1), dt.date(1969, 12, 31)]),
    "timestamp": (
        pa.timestamp("us"),
        [dt.datetime(2026, 1, 1, 2, 3, 4, 5), dt.datetime(1969, 1, 1)],
    ),
    "time": (pa.time64("us"), [dt.time(1, 2, 3, 4), dt.time(0)]),
    "boolean": (pa.bool_(), [True, False]),
    "double": (pa.float64(), [0.1, -1e300]),
    "decimal": (pa.decimal128(12, 2), [Decimal("1.25"), Decimal("-9999999999.99")]),
    "integer": (pa.int64(), [2**62, -1]),
    "small integer": (pa.int16(), [7, -1]),
    "list": (pa.list_(pa.date32()), [[dt.date(2026, 1, 1), None], []]),
}


def small(kind: str, rows: str) -> pa.Table:
    """The memtable: `a` is a key, and `s` has the type."""
    of, (one, two) = COLUMNS[kind]
    s = {"values": [one, two, None], "only NULLs": [None] * 3, "empty": []}[rows]
    return pa.table({"a": pa.array([1, 2, 3][: len(s)], pa.int64()), "s": pa.array(s, of)})


def joined(t: ibis.Table, m: ibis.Table) -> ibis.Table:
    return t.join(m, "a").select("a", "s")


def crossed(t: ibis.Table, m: ibis.Table) -> ibis.Table:
    return m.cross_join(t.select(b="a")).select("a", "s", "b")


def appended(t: ibis.Table, m: ibis.Table) -> ibis.Table:
    """Each row of `t` beside the memtable's own, which never change."""
    return joined(t, m).union(m)


def filtered(t: ibis.Table, m: ibis.Table) -> ibis.Table:
    """The filter reads a string column of the memtable, which DuckDB refused too."""
    return joined(t, m.filter(m.s == "x"))


def counted(t: ibis.Table, m: ibis.Table) -> ibis.Table:
    both = joined(t, m)
    return both.group_by("s").aggregate(n=both.count())


def distinct(t: ibis.Table, m: ibis.Table) -> ibis.Table:
    return joined(t, m).select("s").distinct()


def kept(t: ibis.Table, m: ibis.Table) -> ibis.Table:
    return t.semi_join(m.filter(m.s == "x"), "a")


def rows(t: pa.Table) -> list[str]:
    return sorted(map(repr, t.to_pylist()))


def ids(*i: int) -> pa.Table:
    return pa.table({"a": pa.array(i, pa.int64())})


def check(shape, memtable: pa.Table, engine: str, path) -> None:
    """Three refreshes over a Delta table's change feed, with an insert, a delete and both, give a
    full run's rows, and each runs the delta plan."""

    @sv.transform()
    def view(t):
        return shape(t, ibis.memtable(memtable))

    at, now = str(path / "t"), [2, 2]
    deltalake.write_deltalake(at, ids(*now), configuration={"delta.enableChangeDataFeed": "true"})
    node = view(DeltaSource(at, name="t"))
    node.refresh(engine=engine)
    full = sv.verify(shape(ibis.table({"a": "int64"}, name="t"), ibis.memtable(memtable)))
    for gone, new in ((None, [1, 2, 3]), (2, []), (1, [3, 9])):
        if gone is not None:
            deltalake.DeltaTable(at).delete(f"a = {gone}")
            now = [a for a in now if a != gone]
        if new:
            deltalake.write_deltalake(at, ids(*new), mode="append")
            now += new
        report = node.refresh(engine=engine).nodes[0].report
        assert report is not None
        assert not report.diffed
        assert [source.mode for source in report.sources] == ["change_feed"]
        con = connect()
        con.put("t", ids(*now))
        assert rows(node.to_arrow()) == rows(full.run(con, engine))


@pytest.mark.parametrize("held", ["values", "only NULLs", "empty"])
@pytest.mark.parametrize(
    "kind, engine",
    # A view with a time column can't be read back on Polars and Spark, memtable or not (#7061).
    [(k, e) for k in COLUMNS for e in PROFILED if k != "time" or e == "duckdb"],
)
def test_a_join_with_a_memtable(engine, kind, held, tmp_path):
    check(joined, small(kind, held), engine, tmp_path)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("held", ["values", "empty"])
@pytest.mark.parametrize("shape", [crossed, appended, filtered, counted, distinct, kept])
def test_other_operators_beside_a_memtable(engine, shape, held, tmp_path):
    check(shape, small("string", held), engine, tmp_path)


def test_the_delta_plan_reads_the_memtable_once():
    """The memtable has no changes, so the join's second term is left out, and with it the
    table's old rows."""
    t = ibis.table({"a": "int64"}, name="t")
    query = joined(t, ibis.memtable(small("string", "values")))
    (plan,) = delta_plans(plan_json(connect(), query))
    assert plan.count("virtualTable") == 1
    assert plan.count("namedTable") == plan.count("t$delta") == 1


def test_a_struct_of_a_memtable_stops_over_a_table_of_an_older_sverify(tmp_path, monkeypatch):
    """Such a table has the fields `f0` and `f1`, and rows cast to it by name would be NULL (#6896).
    After a restart the same pipeline stops before it writes."""
    from sverify import engine as runs
    from sverify_polars import engine, expr

    s = pa.array([{"x": 1, "y": "p"}] * 2, pa.struct([("x", pa.int64()), ("y", pa.string())]))
    memtable = pa.table({"a": pa.array([1, 2], pa.int64()), "s": s})

    def view(*rows: int):
        @sv.transform()
        def v(t):
            return joined(t, ibis.memtable(memtable))

        source = StaticSource(ids(*rows), name="t")
        return v(source).write(DeltaSink(str(tmp_path / "v"))), source

    with monkeypatch.context() as old:
        old.setattr(expr, "positional_name", lambda i: f"f{i}")
        old.setattr(engine, "unnamed", lambda t: False)
        old.setattr(runs, "_REFUSALS", {})
        view(1)[0].refresh(engine="polars")
    stored = lambda: deltalake.DeltaTable(str(tmp_path / "v")).to_pyarrow_table()  # noqa: E731
    before = stored()
    assert before.to_pylist() == [{"a": 1, "s": {"f0": 1, "f1": "p"}}]
    with pytest.raises(RouteError, match="loses its field names on Polars"):
        view(1, 2)[0].refresh(engine="polars")
    assert stored().equals(before)
