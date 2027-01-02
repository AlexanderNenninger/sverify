"""Ruling 339 (D79): a sink written before an integer literal counted at its own
digits recomputes once, and keeps its stored column type: the node's narrower
decimal casts up into it (`_sink.sink_types`). Ruling 644 C (#6447): so does an integer
column whose stored type holds the type the report gives, where the engine returns a wider
one."""

import warnings
from decimal import Decimal as D

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.io import Changes, StaticSource

ROWS = pa.table(
    {
        "id": pa.array([1, 2], pa.int64()),
        "d": pa.array([D("0.05"), D("0.10")], pa.decimal128(15, 2)),
    }
)
MORE = pa.table({"id": pa.array([3], pa.int64()), "d": pa.array([D("0.25")], pa.decimal128(15, 2))})


@sv.transform()
def net_before(t):
    """The plan as the reference typed it before D79: `1 - d` at 22 digits."""
    return t.select("id", x=(1 - t.d).cast("decimal(22, 2)"))


@sv.transform()
def net(t):
    return t.select("id", x=1 - t.d)


def _sink(kind: str, tmp_path):
    if kind == "delta":
        pytest.importorskip("deltalake")
        from deltalake import DeltaTable

        from sverify.io import DeltaSink

        uri = str(tmp_path / "net")
        return lambda: DeltaSink(uri, name="net"), lambda: pa.table(
            DeltaTable(uri).to_pyarrow_table()
        )
    pytest.importorskip("pyiceberg")
    from pyiceberg.catalog.sql import SqlCatalog

    from sverify.io import IcebergSink

    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    return lambda: IcebergSink(cat, "db.net"), lambda: cat.load_table("db.net").scan().to_arrow()


@pytest.mark.parametrize("kind", ["delta", "iceberg"])
def test_a_sink_keeps_its_wider_decimal_through_the_recompute(kind, tmp_path):
    sink, read = _sink(kind, tmp_path)
    src = StaticSource(ROWS, name="t")
    net_before(src).write(sink()).refresh()
    stored = net(src).write(sink())
    report = str(stored.refresh())
    assert "the plan changed" in report and "overwrite" in report
    src.apply(Changes(inserts=MORE))
    assert "overwrite" not in str(stored.refresh())
    table = read()
    assert table.schema.field("x").type == pa.decimal128(22, 2)
    got = sorted((r["id"], r["x"]) for r in table.to_pylist())
    assert got == [(1, D("0.95")), (2, D("0.90")), (3, D("0.75"))]


def test_a_new_sink_takes_the_narrower_type(tmp_path):
    pytest.importorskip("deltalake")
    sink, read = _sink("delta", tmp_path)
    net(StaticSource(ROWS, name="t")).write(sink()).refresh()
    assert read().schema.field("x").type == pa.decimal128(16, 2)


INTS = pa.table({"id": pa.array([1, 2], pa.int64()), "a": pa.array([7, None], pa.int16())})
CASTS = {
    "coalesce": "CAST(COALESCE(a, a) AS SMALLINT)",
    "greatest": "CAST(GREATEST(a, a) AS SMALLINT)",
}


def _ints(ids, values):
    return pa.table({"id": pa.array(ids, pa.int64()), "a": pa.array(values, pa.int16())})


def _step(expr):
    return sv.sql(f"SELECT id, {expr} AS x FROM t", name="t")


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("kind", ["delta", "iceberg"])
@pytest.mark.parametrize("form", CASTS)
def test_a_sink_keeps_its_integer_type_where_the_reports_type_fits(form, kind, engine, tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip(engine)
    sink, read = _sink(kind, tmp_path)
    src = StaticSource(INTS, name="t")
    src.pipe(_step("a")).write(sink()).refresh(engine="duckdb")  # Polars stores an int64
    narrow = pa.int16() if kind == "delta" else pa.int32()  # Iceberg has no int16
    assert read().schema.field("x").type == narrow
    node = src.pipe(_step(CASTS[form])).write(sink())
    assert "overwrite" in str(node.refresh(engine=engine))
    rows = [(1, 7), (2, None)]
    for batch in (None, _ints([], []), _ints([3, 4], [32767, None])):
        if batch is not None:
            src.apply(Changes(inserts=batch))
            assert "overwrite" not in str(node.refresh(engine=engine))
            rows += [(r["id"], r["a"]) for r in batch.to_pylist()]
        table = read()
        assert table.schema.field("x").type == narrow
        assert sorted((r["id"], r["x"]) for r in table.to_pylist()) == rows


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("kind", ["delta", "iceberg"])
def test_a_restarted_job_resumes_from_the_kept_integer_type(kind, engine, tmp_path):
    """The table's type differs from the one the engine returns, which is no reason to
    compute the node again."""
    pytest.importorskip("duckdb")
    pytest.importorskip(engine)
    pytest.importorskip("deltalake")
    from deltalake import write_deltalake

    from sverify.io import DeltaSource

    uri = str(tmp_path / "t")
    write_deltalake(uri, INTS)
    sink, read = _sink(kind, tmp_path)

    def job(expr, engine=engine):
        node = DeltaSource(uri, name="t").pipe(_step(expr)).write(sink())
        return str(node.refresh(engine=engine))

    job("a", "duckdb")  # Polars stores an int64
    assert "overwrite" in job(CASTS["coalesce"])
    for i, value in ((3, 32767), (4, None)):
        write_deltalake(uri, _ints([i], [value]), mode="append")
        report = job(CASTS["coalesce"])
        assert "resumed from" in report and "overwrite" not in report
    assert read().schema.field("x").type == (pa.int16() if kind == "delta" else pa.int32())
    rows = sorted((r["id"], r["x"]) for r in read().to_pylist())
    assert rows == [(1, 7), (2, None), (3, 32767), (4, None)]


STEPS = {
    "ibis": [lambda t: t.select("id", x="a")],
    "sql": [_step("a")],
    "cast": [_step(CASTS["coalesce"].replace("SMALLINT", "INTEGER"))],
    "two steps": [lambda t: t.filter(t.id > 0), _step("a")],
}


@pytest.mark.parametrize("again", [False, True])
@pytest.mark.parametrize("steps", STEPS)
def test_a_wider_source_column_is_not_kept_at_the_old_type(steps, again, tmp_path):
    """The node's report is of the source's old schema: its INTEGER says nothing of the
    BIGINT that the source holds now. Only a cast in the query still promises one."""
    pytest.importorskip("deltalake")
    from deltalake import write_deltalake

    from sverify.io import DeltaSource

    uri = str(tmp_path / "t")

    def write(values, arrow):
        table = pa.table({"id": pa.array([1, 2], pa.int64()), "a": pa.array(values, arrow)})
        write_deltalake(uri, table, mode="overwrite", schema_mode="overwrite")

    write([7, None], pa.int32())
    sink, read = _sink("delta", tmp_path)
    first, *others = STEPS[steps]
    node = DeltaSource(uri, name="t").pipe(first)
    for step in others:
        node = node.pipe(step)
    node = node.write(sink())
    node.refresh(engine="duckdb")
    if again:  # as after a check that fired
        node._stage = None
    wide = 9 if steps == "cast" else 2**40
    write([wide, 8], pa.int64())
    node.refresh(engine="duckdb")
    assert read().schema.field("x").type == (pa.int32() if steps == "cast" else pa.int64())
    assert sorted((r["id"], r["x"]) for r in read().to_pylist()) == [(1, wide), (2, 8)]


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("kind", ["delta", "iceberg"])
def test_an_integer_the_stored_type_may_not_hold_takes_the_nodes_type(kind, engine, tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip(engine)
    sink, read = _sink(kind, tmp_path)
    src = StaticSource(INTS, name="t")
    src.pipe(_step("a")).write(sink()).refresh(engine="duckdb")  # Polars stores an int64
    src.pipe(_step("CAST(a AS BIGINT) + 40000")).write(sink()).refresh(engine=engine)
    assert read().schema.field("x").type == pa.int64()
    assert sorted((r["id"], r["x"]) for r in read().to_pylist()) == [(1, 40007), (2, None)]


@pytest.mark.parametrize("kind", ["delta", "iceberg"])
@pytest.mark.parametrize(
    ("value", "kept"), [("CAST([v.c] AS INTEGER[])", pa.int32()), ("[v.c]", pa.int64())]
)
def test_a_list_of_integers_keeps_its_type(value, kept, kind, tmp_path):
    """Polars gives a `VALUES` integer 64 bits and gave it 32 (#6447): a list of one in a
    table stored before still takes the rows. The query is another than the table's, so a
    computed list, whose type doesn't fit the stored one, gives the table its own (#6737)."""
    pytest.importorskip("duckdb")
    pytest.importorskip("polars")
    sink, read = _sink(kind, tmp_path)
    lists = pa.array([[5], [None]], pa.list_(pa.int32()))
    before = StaticSource(pa.table({"id": INTS["id"], "x": lists}), name="t")
    before.pipe(lambda t: t.select("id", "x")).write(sink()).refresh(engine="duckdb")
    assert read().schema.field("x").type.value_type == pa.int32()
    src = StaticSource(INTS, name="t")
    step = f"SELECT id, {value} AS x FROM t CROSS JOIN (VALUES (5), (NULL)) v(c)"
    node = src.pipe(sv.sql(step, name="t")).write(sink())
    for batch in (None, _ints([], []), _ints([3], [1])):
        if batch is not None:
            src.apply(Changes(inserts=batch))
        report = str(node.refresh(engine="polars"))
        assert ("the plan changed" in report) == (batch is None)
    assert read().schema.field("x").type.value_type == kept
    rows = sorted((r["id"], str(r["x"])) for r in read().to_pylist())
    assert rows == sorted((i, x) for i in (1, 2, 3) for x in ("[5]", "[None]"))


@pytest.mark.parametrize("kind", ["delta", "iceberg"])
def test_a_list_from_a_wider_source_is_not_kept_at_the_old_type(kind, tmp_path):
    """The report is of the source's old schema, so it doesn't say that the values fit."""
    pytest.importorskip("duckdb")
    pytest.importorskip("deltalake")
    from deltalake import write_deltalake

    from sverify.io import DeltaSource

    uri = str(tmp_path / "t")

    def write(values, dtype):
        rows = {"id": pa.array([1], pa.int64()), "a": pa.array([values], pa.list_(dtype))}
        write_deltalake(uri, pa.table(rows), mode="overwrite", schema_mode="overwrite")

    write([7, None], pa.int32())
    sink, read = _sink(kind, tmp_path)
    node = DeltaSource(uri, name="t").pipe(lambda t: t.select("id", x="a")).write(sink())
    node.refresh(engine="duckdb")
    assert read().schema.field("x").type.value_type == pa.int32()
    write([2**40, None], pa.int64())
    node.refresh(engine="duckdb")
    assert read().schema.field("x").type.value_type == pa.int64()
    assert read()["x"].to_pylist() == [[2**40, None]]


COMPUTED = {
    "sql": _step("[a]"),
    "coalesce": _step("COALESCE(CAST([a] AS SMALLINT[]), [a])"),
    "ibis": lambda t: t.select("id", x=ibis.array([t.a])),
}
SECOND = {
    "sql": sv.sql("SELECT id, x FROM s", name="s"),
    "group": sv.sql("SELECT x, max(id) AS id FROM s GROUP BY x", name="s"),
    "ibis": lambda t: t.filter(t.id > 0),
}


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("stored", [True, False], ids=["stored", "fused"])
@pytest.mark.parametrize("second", SECOND)
@pytest.mark.parametrize("first", COMPUTED)
def test_a_second_step_reads_a_computed_list_as_the_first_gives_it(
    first, second, stored, engine, tmp_path
):
    """It read the list at Ibis's type and stored it as a narrow one again (#6737)."""
    pytest.importorskip(engine)
    sink, read = _sink("delta", tmp_path / "b")
    step = StaticSource(INTS, name="t").pipe(COMPUTED[first])
    if stored:
        step = step.write(_sink("delta", tmp_path / "a")[0]())
    node = step.pipe(SECOND[second]).write(sink())
    node.refresh(engine=engine)
    assert read().schema.field("x").type.value_type == pa.int64()
    assert sorted((r["id"], r["x"]) for r in read().to_pylist()) == [(1, [7]), (2, [None])]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("sql", ["TINYINT", "SMALLINT", "INTEGER", "BIGINT"])
def test_a_cast_list_is_stored_as_the_cast_number_is(sql, engine, tmp_path):
    """Each cast is to the type that its operand has already (ruling 675 C13)."""
    sink, read = _sink("delta", tmp_path)
    type_ = {"TINYINT": pa.int8(), "SMALLINT": pa.int16(), "INTEGER": pa.int32()}
    type_ = type_.get(sql, pa.int64())
    rows = pa.table({"id": INTS["id"], "a": pa.array([7, None], type_)})
    step = f"SELECT id, CAST(a AS {sql}) AS n, CAST([a] AS {sql}[]) AS x FROM t"
    StaticSource(rows, name="t").pipe(sv.sql(step, name="t")).write(sink()).refresh(engine=engine)
    schema = read().schema
    assert (schema.field("n").type, schema.field("x").type.value_type) == (type_, type_)
    assert sorted(map(str, read().to_pylist())) == [
        "{'id': 1, 'n': 7, 'x': [7]}",
        "{'id': 2, 'n': None, 'x': [None]}",
    ]
