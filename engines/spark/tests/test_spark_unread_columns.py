"""A column the plan leaves out does not stop its run on Spark (#6470, #6471):
an empty table's lists and maps, and a type Spark's loader does not read."""

import datetime as dt

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify._state import arrow_of
from sverify.errors import UnsupportedError
from sverify.io import Changes, StaticSource

STRUCT = pa.struct([("x", pa.int32()), ("y", pa.string())])
UNREAD = {
    "struct": ("STRUCT(x INTEGER, y VARCHAR)", STRUCT, {"x": 1, "y": "a"}),
    "list": ("INTEGER[]", pa.list_(pa.int32()), [1]),
    "map": ("MAP(VARCHAR, INTEGER)", pa.map_(pa.string(), pa.int32()), [("a", 1)]),
}


def _table(arrow, value, rows):
    values = [value, None][:rows]
    return pa.table({"k": pa.array([1, 2][:rows], pa.int32()), "c": pa.array(values, arrow)})


@pytest.mark.parametrize("rows", [2, 0])
@pytest.mark.parametrize("of", UNREAD)
def test_a_column_no_plan_reads_stops_no_run(of, rows, spark):
    """Neither the query's run nor the check of the bound, which reads `w` also
    where the query does not."""
    sql, arrow, value = UNREAD[of]
    con = sv.connect("duckdb")
    con.put("w", _table(arrow, value, rows))
    con.put("t", pa.table({"a": pa.array([7], pa.int64())}))
    for query, want in (
        ("SELECT k FROM w", [{"k": k} for k in range(1, rows + 1)]),
        ("SELECT count(*) AS n FROM w", [{"n": rows}]),
        ("SELECT a FROM t", [{"a": 7}]),
    ):
        report = sv.verify(
            query,
            tables={"t": {"a": "BIGINT"}, "w": {"k": "INTEGER", "c": sql}},
            requires={"w": ["k BETWEEN 1 AND 3"]},
        )
        assert report.verdict == "proved"
        got = report.run(con, spark).to_pylist()
        assert sorted(got, key=lambda r: list(r.values())) == want


@pytest.mark.parametrize("rows", [2, 0])
def test_a_refresh_leaves_out_a_struct_and_keeps_a_partition_column(rows, spark, tmp_path):
    """The source is read as files, whose partition values are the log's."""
    pytest.importorskip("deltalake")
    from deltalake import DeltaTable, write_deltalake

    from sverify.io import DeltaSink, DeltaSource

    uri, out = str(tmp_path / "w"), str(tmp_path / "out")
    data = _table(STRUCT, {"x": 1, "y": "a"}, rows).append_column(
        "p", pa.array(["u"] * rows, pa.string())
    )
    write_deltalake(uri, data, partition_by=["p"])
    node = DeltaSource(uri, name="w").pipe(lambda w: w.select("k", "p")).write(DeltaSink(out))
    node.refresh(engine=spark)
    more = pa.table({"k": pa.array([3], pa.int32()), "c": pa.array([None], STRUCT), "p": ["v"]})
    write_deltalake(uri, more, mode="append")
    node.refresh(engine=spark)
    got = DeltaTable(out).to_pyarrow_table().to_pylist()
    want = [(k, "u") for k in range(1, rows + 1)] + [(3, "v")]
    assert sorted((r["k"], r["p"]) for r in got) == want


#: Columns Spark's loader has no type for.
UNTYPED = {
    "struct": (STRUCT, {"x": 1, "y": "a"}),
    "list": (pa.list_(STRUCT), [{"x": 1, "y": None}]),
    "map": (pa.map_(pa.string(), STRUCT), [("a", {"x": 1, "y": "a"})]),
}
FILTERS = {
    "sql": sv.sql("SELECT k FROM w WHERE k > 0"),
    "ibis": lambda w: w.filter(w.k > 0).select("k"),
    "group": sv.sql("SELECT k, count(*) AS n FROM w WHERE k > 0 GROUP BY k"),
}


@pytest.mark.filterwarnings("error::sverify.errors.SverifyWarning")
@pytest.mark.parametrize("rows", [2, 0])
@pytest.mark.parametrize("step", FILTERS)
@pytest.mark.parametrize("of", UNTYPED)
def test_a_filter_refreshes_over_a_column_without_a_spark_type(of, step, rows, spark, tmp_path):
    """The pipeline keeps the source's rows in Spark's store (#6533): through an insert, an
    empty batch, a delete and a new job, and no state is added up in the driver."""
    pytest.importorskip("deltalake")
    from deltalake import DeltaTable, write_deltalake

    from sverify.io import DeltaSink, DeltaSource

    uri, out = str(tmp_path / "w"), str(tmp_path / "out")
    arrow, value = UNTYPED[of]

    def data(ks):
        values = [value if k % 2 else None for k in ks]
        return pa.table({"k": pa.array(ks, pa.int32()), "c": pa.array(values, arrow)})

    def job():
        return DeltaSource(uri, name="w").pipe(FILTERS[step]).write(DeltaSink(out))

    def stored():
        return sorted(r["k"] for r in DeltaTable(out).to_pyarrow_table().to_pylist())

    ks = [1, 2][:rows]
    write_deltalake(uri, data(ks))
    node = job()
    node.refresh(engine=spark)
    assert stored() == ks
    for batch in ([3, 4, 0], []):
        write_deltalake(uri, data(batch), mode="append")
        node.refresh(engine=spark)
    assert stored() == [*ks, 3, 4]
    DeltaTable(uri).delete("k = 3")
    node.refresh(engine=spark)
    assert stored() == [*ks, 4]
    write_deltalake(uri, data([5]), mode="append")
    job().refresh(engine=spark)
    assert stored() == [*ks, 4, 5]


class _Copied(StaticSource):
    """A source whose rows the pipeline keeps in the engine's store, as it does those of a
    `VersionedSource` that hands over Arrow tables."""

    _vouches = None


@pytest.mark.filterwarnings("error::sverify.errors.SverifyWarning")
@pytest.mark.parametrize("source", [_Copied, StaticSource])
@pytest.mark.parametrize("of", ["struct", "null struct", "list", "map"])
def test_an_aggregate_refreshes_over_rows_with_a_column_without_a_spark_type(of, source, spark):
    """The rows come as an Arrow table (#6568); `test_store_pruned.py` has the other steps."""
    arrow, value = UNTYPED[of.removeprefix("null ")]

    def data(ks):
        values = [value if k % 2 and not of.startswith("null") else None for k in ks]
        return pa.table({"k": pa.array(ks, pa.int64()), "c": pa.array(values, arrow)})

    src = source(data([1, 2, 3]), name="w")
    node = src.pipe(sv.sql("SELECT k, count(*) AS n FROM w GROUP BY k", name="w"))
    node.refresh(engine=spark)
    src.apply(Changes(inserts=data([3, 4])))
    node.refresh(engine=spark, audit=True)
    src.apply(Changes(deletes=data([1, 3])))
    node.refresh(engine=spark, audit=True)
    rows = arrow_of(node._stage.view.state).to_pylist()
    assert {(r["k"], r["n"]) for r in rows} == {(2, 1), (3, 1), (4, 1)}


@pytest.mark.parametrize("value", [None, {"x": 1, "y": "a"}])
@pytest.mark.parametrize(
    "step",
    [
        lambda w: w.filter(w.k > 0).select("k", "c"),
        lambda w: w.filter(w.c.notnull()).select("k"),
        sv.sql("SELECT k FROM w WHERE c IS NOT NULL"),
    ],
    ids=["output", "condition", "sql-condition"],
)
def test_a_filter_that_reads_a_struct_is_refused_also_where_all_are_null(
    step, value, spark, tmp_path
):
    """It would run until the first value arrives."""
    pytest.importorskip("deltalake")
    from deltalake import write_deltalake

    from sverify.io import DeltaSink, DeltaSource
    from sverify.routes import RouteError

    uri = str(tmp_path / "w")
    write_deltalake(uri, _table(STRUCT, value, 2))
    node = DeltaSource(uri, name="w").pipe(step)
    with pytest.raises((RouteError, TypeError), match="struct"):
        node.write(DeltaSink(str(tmp_path / "out"))).refresh(engine=spark)


def test_a_column_the_plan_names_still_needs_a_type():
    """Left out only where no read of the plan names it, also when the session
    already holds the table."""
    from sverify_spark.engine import _typed

    table = pa.table({"k": [1], "n": pa.array([dt.datetime(2026, 1, 1)], pa.timestamp("ns"))})
    assert _typed(table, {"k"}).column_names == ["k"]
    with pytest.raises(TypeError, match="ns"):
        _typed(table, {"k", "n"})
    with pytest.raises(TypeError, match="ns"):  # `count(*)` needs a column
        _typed(table.select(["n"]), set())


def test_a_scan_keeps_each_column_s_own_id_and_name():
    from sverify._scan import EqualityDelete, Scan
    from sverify_spark.engine import _typed

    schema = pa.schema([("s", STRUCT), ("k", pa.int64()), ("p", pa.string())])
    scan = Scan(
        files=("f",),
        schema=schema,
        field_ids=(1, 2, 3),
        physical=("c1", "c2", "c3"),
        partitions=pa.table({"file": ["f"], "p": ["u"]}),
    )
    got = _typed(scan, {"k", "p"})
    assert (got.schema.names, got.field_ids, got.physical) == (["k", "p"], (2, 3), ("c2", "c3"))
    assert got.partition_columns() == ["p"]
    deleted = Scan(
        files=("f",), schema=schema, equality=(EqualityDelete("d", (1,), ("s",), ("f",)),)
    )
    with pytest.raises(TypeError, match="struct"):
        _typed(deleted, {"k"})


@pytest.mark.parametrize("nulls", [False, True])
@pytest.mark.parametrize(
    "query", ["SELECT k FROM w WHERE k > 0", "SELECT k, count(*) AS n FROM w GROUP BY k"]
)
def test_a_quarantine_over_a_struct_is_refused_by_name(query, nulls, spark):
    """A copy with every column can't hold it (#6587), all NULL or not. Without the
    quarantine, the message's way out, the node runs."""
    arrow, value = UNTYPED["struct"]
    values = pa.array([None if nulls else value, None], arrow)
    src = _Copied(pa.table({"k": pa.array([1, -2], pa.int64()), "c": values}), name="w")
    split = sv.transform(requires={"w": [_.k > -1]}, on_violation="quarantine")
    aside = split(lambda w: sv.sql(query, tables={"w": w}))(src)
    with pytest.raises(UnsupportedError, match='column `c` .*keeps it; .*"quarantine" and "hold"'):
        aside.refresh(engine=spark)
    src.pipe(sv.sql(query, name="w")).refresh(engine=spark)


MAPS = {
    "map": (pa.map_(pa.string(), pa.int64()), [("k", 1)]),
    "list": (pa.list_(pa.map_(pa.string(), pa.int64())), [[("k", 1)]]),
    "struct": (pa.struct([("m", pa.map_(pa.string(), pa.int64()))]), {"m": [("k", 1)]}),
}


@pytest.mark.parametrize("kind", MAPS)
@pytest.mark.parametrize("policy", ["error", "quarantine", "hold"])
def test_a_map_that_nothing_reads(tmp_path, kind, policy, spark):
    """Spark compares no maps, and a quarantine tells rows apart by every column: refused at
    the first run, not at the first delete (#6663). Otherwise a delete goes on."""
    deltalake = pytest.importorskip("deltalake")
    from sverify._quarantine import decode_row
    from sverify.io import DeltaSink, DeltaSource

    arrow, value = MAPS[kind]
    given = [1, 2] if policy == "error" else [-1, 1, 2]
    rows = pa.table({"id": pa.array(given, pa.int64()), "c": pa.array([value] * len(given), arrow)})
    path, out = str(tmp_path / "t"), str(tmp_path / "out")
    deltalake.write_deltalake(path, rows)
    if policy == "hold":
        deltalake.DeltaTable(path).delete("id < 0")
    step = sv.transform(requires={"t": [_.id > 0]}, on_violation=policy)(lambda t: t.select("id"))

    def refreshed(engine):
        job = DeltaSource(path, name="t").pipe(step).write(DeltaSink(out))
        job.refresh(engine=engine)
        return sorted(r["id"] for r in deltalake.DeltaTable(out).to_pyarrow_table().to_pylist())

    assert refreshed("duckdb") == [1, 2]
    filled = deltalake.DeltaTable(out).version()
    if policy != "error":
        for _i in range(2):  # over the sink that another engine filled, which stays as it is
            with pytest.raises(UnsupportedError, match='column `c` .*map.*"error"'):
                refreshed(spark)
        assert deltalake.DeltaTable(out).version() == filled
        if policy == "quarantine":  # its table can still be read, the map included
            (aside,) = deltalake.DeltaTable(out + "_quarantine").to_pyarrow_table().to_pylist()
            assert decode_row(aside["row"]) == rows.slice(0, 1).to_pylist()[0]
        return
    assert refreshed(spark) == [1, 2]
    deltalake.DeltaTable(path).delete("id = 1")
    assert refreshed(spark) == [2]


@pytest.mark.parametrize("kind", MAPS)
@pytest.mark.parametrize("policy", ["quarantine", "hold"])
@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_another_engine_compares_a_map(tmp_path, kind, policy, engine):
    """The way on that Spark's refusal names: a delete goes on there."""
    deltalake = pytest.importorskip("deltalake")
    from sverify.io import DeltaSource

    arrow, value = MAPS[kind]
    rows = pa.table({"id": pa.array([1, 2], pa.int64()), "c": pa.array([value, value], arrow)})
    path = str(tmp_path / "t")
    deltalake.write_deltalake(path, rows)
    step = sv.transform(requires={"t": [_.id > 0]}, on_violation=policy)(lambda t: t.select("id"))
    job = DeltaSource(path, name="t").pipe(step)
    job.refresh(engine=engine)
    deltalake.DeltaTable(path).delete("id = 1")
    job.refresh(engine=engine)
    assert job.to_arrow()["id"].to_pylist() == [2]


@pytest.mark.parametrize("nulls", [False, True])
def test_a_source_with_only_nested_columns_is_refused_by_name(nulls, spark):
    """No plain column can carry the count of its rows (ruling 656 A4)."""
    arrow, value = UNTYPED["struct"]
    rows = pa.table({"c": pa.array([None if nulls else value], arrow)})
    t = StaticSource(pa.table({"k": [1]}), name="t")
    pick = sv.transform()(lambda t, w: sv.sql("SELECT k FROM t", tables={"t": t}))
    node = pick(t, _Copied(rows, name="w"))
    with pytest.raises(UnsupportedError, match="column `c` .*keeps it") as e:
        node.refresh(engine=spark)
    assert "quarantine" not in str(e.value)
