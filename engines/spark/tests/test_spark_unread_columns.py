"""A column the plan leaves out does not stop its run on Spark (#6470, #6471):
an empty table's lists and maps, and a type Spark's loader does not read."""

import datetime as dt

import pyarrow as pa
import pytest

import sverify as sv
from sverify._state import arrow_of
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


#: Steps for which the checker says that every column is read.
WHOLE = {
    "group": "SELECT g, count(*) AS n FROM w GROUP BY g",
    "distinct": "SELECT DISTINCT g FROM w",
    "count": "SELECT count(*) AS n FROM w",
    "left": "SELECT w.k, v.k AS n FROM w LEFT JOIN w v ON w.k = v.g",
    "window": "SELECT k, row_number() OVER (PARTITION BY g ORDER BY k) AS n FROM w",
}


class _Copied(StaticSource):
    """A source whose rows the pipeline keeps in the engine's store, as it does those of a
    `VersionedSource` that hands over Arrow tables."""

    _vouches = None


@pytest.mark.filterwarnings("error::sverify.errors.SverifyWarning")
@pytest.mark.parametrize("source", [_Copied, StaticSource])
@pytest.mark.parametrize("step", WHOLE)
@pytest.mark.parametrize("of", ["struct", "null struct", "list", "map"])
def test_a_step_that_reads_whole_rows_refreshes_over_a_column_without_a_spark_type(
    of, step, source, spark
):
    """The store holds a stand-in for the column (#6568), through an insert and an audited
    delete, and the rows are DuckDB's."""
    arrow, value = UNTYPED[of.removeprefix("null ")]
    if of.startswith("null"):
        value = None

    def data(ks):
        gs = pa.array([k % 3 for k in ks], pa.int64())
        values = [value if k % 2 else None for k in ks]
        return pa.table({"k": pa.array(ks, pa.int64()), "g": gs, "c": pa.array(values, arrow)})

    def views(engine):
        src = source(data([1, 2, 3, 4, 5]), name="w")
        node = src.pipe(sv.sql(WHOLE[step], name="w"))
        for change in (None, Changes(inserts=data([6, 7])), Changes(deletes=data([2, 3]))):
            if change is not None:
                src.apply(change)
            node.refresh(engine=engine, audit=change is not None)
            yield sorted(map(str, arrow_of(node._stage.view.state).to_pylist()))

    assert list(views(spark)) == list(views("duckdb"))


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
