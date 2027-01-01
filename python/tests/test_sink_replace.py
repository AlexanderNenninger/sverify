"""A sink's rows replaced by files the view's engine writes (#3746, ruling 449).

The first write of a sink and every replace of its rows (contents another
writer left, another plan's rows) commit Parquet files the engine writes
(`Store.write_files`), on DuckDB, Polars and Spark: the state never comes
back to the process as an Arrow table. These tests make the Arrow path fail,
replace a table another writer created, and check what the replace leaves:
the table's earlier files and log, no files of a write that was refused, and
footer bounds that bound the values."""

import glob
import json
import math
import os
import warnings

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _
from pyiceberg.catalog.sql import SqlCatalog

import sverify as sv
import sverify.errors
from _engines import PROFILED
from sverify._state import store_for
from sverify.io import DeltaSink, DeltaSource, IcebergSink, StaticSource
from sverify.io._sink import SinkChange, _file_nulls, file_leaves
from sverify.io.delta import _bound, footer_stats
from test_io_engine_sinks import add_check_unchecked

ROWS = pa.table({"id": pa.array([1, 2, 3, 3], pa.int64()), "x": [0.5, 2.0, 1.0, 1.0]})


@sv.transform(ensures=[_.x >= 0.0])
def positive(t):
    return t.filter(t.x >= 0.0).select("id", "x")


def no_arrow(monkeypatch):
    """The Arrow path fails: the state is never collected for a write."""

    def fail(*args, **kwargs):
        raise AssertionError("the sink collected the state through Arrow")

    monkeypatch.setattr(SinkChange, "table", property(fail))
    monkeypatch.setattr("sverify.io.delta.write_deltalake", fail)


def sorted_rows(t: pa.Table) -> list:
    return sorted(t.select(["id", "x"]).to_pylist(), key=lambda r: (r["id"], r["x"]))


@pytest.mark.parametrize("engine", PROFILED)
def test_a_delta_sink_is_created_and_replaced_by_its_engine(tmp_path, monkeypatch, engine):
    path = tmp_path / "out"
    # Another writer's table: the first write replaces its rows.
    write_deltalake(path, pa.table({"other": ["a", "b"]}))
    node = positive(StaticSource(ROWS, name="t")).write(DeltaSink(str(path)))
    with monkeypatch.context() as m, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        no_arrow(m)
        write = node.refresh(engine=engine).writes[0]
    assert (write.mode, write.inserts) == ("overwrite", 4)
    dt = DeltaTable(str(path))
    assert sorted_rows(dt.to_pyarrow_table()) == sorted_rows(ROWS)
    # The engine's files sit in a directory of their own; the other writer's
    # version is still there to read, its files and log untouched.
    assert all("/sverify-" in f for f in dt.file_uris())
    assert DeltaTable(str(path), version=0).to_pyarrow_table().column_names == ["other"]
    assert "delta.constraints.sverify_1" in dt.metadata().configuration


def test_a_replace_whose_constraint_fails_keeps_the_files_it_committed(tmp_path, monkeypatch):
    """#4320 (H1, I1, J1, K1): the replace commits, then adding its CHECK
    fails. The committed version's files stay; the next refresh adds the
    CHECK."""
    from deltalake.table import TableAlterer

    path = tmp_path / "out"
    write_deltalake(path, pa.table({"other": ["a", "b"]}))
    node = positive(StaticSource(ROWS, name="t")).write(DeltaSink(str(path)))

    add = TableAlterer.add_constraint

    def fail(self, *args, **kwargs):
        if "commit_properties" not in kwargs:  # the scratch table's, not the sink's
            return add(self, *args, **kwargs)
        raise OSError("the CHECK's commit failed")

    with monkeypatch.context() as m, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        no_arrow(m)
        m.setattr(TableAlterer, "add_constraint", fail)
        with pytest.raises(OSError, match="CHECK"):
            node.refresh(engine="duckdb")
    assert sorted_rows(DeltaTable(str(path)).to_pyarrow_table()) == sorted_rows(ROWS)
    node.refresh(engine="duckdb")
    dt = DeltaTable(str(path))
    assert "delta.constraints.sverify_1" in dt.metadata().configuration
    assert sorted_rows(dt.to_pyarrow_table()) == sorted_rows(ROWS)


@pytest.mark.parametrize("native", [True, False], ids=["native", "arrow"])
def test_a_writer_between_a_replace_and_its_check_is_a_foreign_commit(
    tmp_path, monkeypatch, native
):
    """#5889: another writer appends a row after the replace's rows and before the commit
    that adds the CHECKs. That commit must not land on top of it, where it would record
    the contract of the replace's rows for a table that holds the foreign row too: the
    refresh raises `ConcurrentWriteError`, and the next one computes the sink again.

    The native path writes the rows, and `_commit_replace` returns, before the CHECK commit
    reloads the table: the foreign row comes in right there. The Arrow path has no such
    reload, so the row comes in as the commit starts."""
    from deltalake.table import TableAlterer

    path = tmp_path / "out"
    write_deltalake(path, pa.table({"other": ["a", "b"]}))
    node = positive(StaticSource(ROWS, name="t")).write(DeltaSink(str(path)))
    foreign = pa.table({"id": pa.array([99], pa.int64()), "x": [1.0]})
    add, commit = TableAlterer.add_constraint, DeltaSink._commit_replace

    def after_the_replace_commit(self, *args, **kwargs):
        out = commit(self, *args, **kwargs)
        write_deltalake(path, foreign, mode="append")
        return out

    def as_the_check_commit_starts(self, *args, **kwargs):
        if "commit_properties" in kwargs:  # the sink's, not the scratch table's
            write_deltalake(path, foreign, mode="append")
        return add(self, *args, **kwargs)

    with monkeypatch.context() as m, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if native:
            no_arrow(m)
            m.setattr(DeltaSink, "_commit_replace", after_the_replace_commit)
        else:
            m.setattr(TableAlterer, "add_constraint", as_the_check_commit_starts)
        with pytest.raises(sverify.errors.ConcurrentWriteError):
            node.refresh(engine="duckdb")
    held = DeltaTable(str(path))
    assert "delta.constraints.sverify_1" not in held.metadata().configuration
    assert 99 in held.to_pyarrow_table()["id"].to_pylist()
    node.refresh(engine="duckdb")
    held = DeltaTable(str(path))
    assert "delta.constraints.sverify_1" in held.metadata().configuration
    assert sorted_rows(held.to_pyarrow_table()) == sorted_rows(ROWS)


@pytest.mark.parametrize("engine", PROFILED)
def test_an_iceberg_sink_is_created_and_replaced_by_its_engine(tmp_path, monkeypatch, engine):
    warnings.filterwarnings("ignore", module="pyiceberg")
    catalog = SqlCatalog("t", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
    catalog.create_namespace("db")
    other = catalog.create_table("db.out", schema=pa.schema([("other", pa.string())]))
    other.append(pa.table({"other": ["a", "b"]}))
    snap = other.current_snapshot()
    assert snap is not None
    first = snap.snapshot_id
    node = positive(StaticSource(ROWS, name="t")).write(IcebergSink(catalog, "db.out"))
    with monkeypatch.context() as m:
        no_arrow(m)
        m.setattr("sverify.io.iceberg._dataframe_to_data_files", lambda *a, **k: 1 / 0)
        write = node.refresh(engine=engine).writes[0]
    assert (write.mode, write.inserts) == ("overwrite", 4)
    t = catalog.load_table("db.out")
    assert sorted_rows(t.scan().to_arrow()) == sorted_rows(ROWS)
    assert t.scan(snapshot_id=first).to_arrow().column_names == ["other"]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_refused_replace_leaves_no_files(tmp_path, monkeypatch, engine):
    """A source whose files break its own CHECK constraint discharges the
    precondition, so the guarantee is proved over rows that break it. The
    engine finds them before the commit (#3122): nothing is committed, and
    the files it wrote are removed."""
    src = tmp_path / "payments"
    write_deltalake(src, pa.table({"id": [1, 2], "amount": [100, -700]}))
    add_check_unchecked(src, "non_negative", "amount >= 0")

    @sv.transform(requires={"payments": [_.amount >= 0]}, ensures=[_.amount >= 0])
    def paid(payments):
        return payments.select("id", "amount")

    path = tmp_path / "out"
    write_deltalake(path, pa.table({"other": ["a"]}))
    node = paid(DeltaSource(str(src), name="payments")).write(DeltaSink(str(path)))
    with monkeypatch.context() as m, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        no_arrow(m)
        with pytest.raises(sverify.errors.PostconditionError, match="1 row.s. break amount >= 0"):
            node.refresh(engine=engine)
    assert not glob.glob(str(path / "sverify-*"))
    assert DeltaTable(str(path)).version() == 0


@pytest.mark.parametrize("engine", PROFILED)
def _order(v):
    """-0.0 below 0.0, as Iceberg and arrow-rs's kernels (delta-rs, DataFusion)
    order doubles: every reader that skips files must find the file."""
    if isinstance(v, float):
        return (v, math.copysign(1.0, v))
    return v


def _recorded(fmt: str, f: str, schema: pa.Schema, bounded) -> dict:
    """The bounds a sink records for the file `f`, per column: Delta's from
    `footer_stats` (JSON, timestamps as text), Iceberg's the footer's own."""
    if fmt == "delta":
        stats = json.loads(footer_stats(f, schema, bounded))
        lo, hi = stats.get("minValues", {}), stats.get("maxValues", {})
        return {c: (lo[c], hi[c]) for c in lo}
    meta = pq.ParquetFile(f).metadata
    leaves = {meta.schema.column(j).path: j for j in range(meta.num_columns)}
    out = {}
    for field in schema:
        if not bounded(field.type):
            continue
        j = leaves[field.name]
        groups = [meta.row_group(g).column(j).statistics for g in range(meta.num_row_groups)]
        ranged = [st for st in groups if st is not None and st.has_min_max]
        if ranged and len(ranged) == len(groups):
            out[field.name] = (
                min((st.min for st in ranged), key=_order),
                max((st.max for st in ranged), key=_order),
            )
    return out


@pytest.mark.parametrize("fmt", ["delta", "iceberg"])
@pytest.mark.parametrize("engine", PROFILED)
def test_footer_bounds_bound_the_values(tmp_path, engine, fmt):
    """Every bound a sink records from a footer bounds the values of its
    file, -0.0 below 0.0, for every type the engine's runtime takes bounds
    of (`footer_bounds`, the engine's `parquet-writer` fact)."""
    nan = float("nan")
    table = pa.table(
        {
            "i": pa.array([-(2**63), 2**63 - 1, None, 0], pa.int64()),
            "d": pa.array([nan, -0.0, 1.5, None], pa.float64()),
            "e": pa.array([-0.0, -0.0, None, None], pa.float64()),
            "z": pa.array([-0.0, 0.0, None, None], pa.float64()),
            "y": pa.array([0.0, -0.0, None, None], pa.float64()),
            "m": pa.array([-0.0, 0.0, 1.0, None], pa.float64()),
            "s": pa.array(["", "z" * 100, None, "a"]),
            "t": pa.array([0, 2**50, None, 1], pa.timestamp("us", "UTC")),
        }
    )
    store = store_for(engine)
    state = store.kept(table.append_column("__weight", pa.array([1] * 4, pa.int64())))
    files = store.write_files(state, table.schema, str(tmp_path / "w"))
    assert files
    for f in files:
        back = pq.read_table(f)
        for c, (lo, hi) in _recorded(fmt, f, table.schema, store.footer_bounds).items():
            t = table.schema.field(c).type
            assert store.footer_bounds(t)
            assert lo == lo and hi == hi, (c, lo, hi)  # no NaN bound
            values = [v for v in back.column(c).to_pylist() if v is not None and v == v]
            if fmt == "delta":  # as Delta's JSON writes them
                values = [_bound(v, t) for v in values]
            assert all(_order(lo) <= _order(v) <= _order(hi) for v in values), (c, lo, hi)


#: Who refuses the NULL of a column that the source declares without: the sink, or the
#: engine itself.
REFUSED_NULL = {
    "duckdb": "1 row.s. break",
    "polars": "nullable is false",
    "spark": "EXPRESSION_ENCODING_FAILED",
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("held", [[1, 2], []], ids=["beside rows", "alone"])
def test_a_job_goes_on_after_a_refused_null(tmp_path, held, engine):
    """#6414: DuckDB wrote `x` as an optional column, as its table had held a NULL, and
    pyiceberg refused the file of each refresh until the job was restarted."""
    catalog = SqlCatalog(
        "test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{tmp_path}/warehouse"
    )
    catalog.create_namespace("db")
    source = tmp_path / "t"
    # Or the source refuses the NULL that they count.
    no_stats = {"delta.dataSkippingNumIndexedCols": "0"}

    def put(*xs):
        rows = pa.table({"x": pa.array(xs, pa.int64())})
        write_deltalake(source, rows, mode="append", configuration=no_stats)

    if held:
        put(*held)
    put(None)
    add_check_unchecked(source, "known", "x IS NOT NULL")
    there = sv.transform(requires={"t": [_.x.notnull()]}, ensures=[_.x.notnull()])
    node = there(lambda t: t.select("x"))(DeltaSource(str(source), name="t"))
    kept = node.write(IcebergSink(catalog, "db.out"))
    for _again in range(2):
        with pytest.raises(Exception, match=REFUSED_NULL[engine]):
            kept.refresh(engine=engine)
    DeltaTable(str(source)).delete("x IS NULL")
    for more in ([], [3], [4]):
        if more:
            put(*more)
        held = held + more
        kept.refresh(engine=engine)
        table = catalog.load_table("db.out")
        assert sorted(table.scan().to_arrow()["x"].to_pylist()) == held
        assert all(f.file.record_count for f in table.scan().plan_files())
    assert table.schema().find_field("x").required


INT = pa.int64()
STRUCT = pa.struct([("a", INT)])
#: Each nested type, the engines that hold it in a node, and values that aren't NULL but that a
#: leaf of the file counts as one, beside a filled one.
NESTED = {
    "list": (pa.list_(INT), ("duckdb", "polars", "spark"), [[1], [], [None]]),
    "map": (pa.map_(pa.string(), INT), ("duckdb", "polars"), [[("k", 1)], [], [("k", None)]]),
    "struct": (STRUCT, ("polars",), [{"a": 1}, {"a": None}]),
    "list of structs": (
        pa.list_(STRUCT),
        ("polars",),
        [[{"a": 1}], [], [None], [{"a": None}]],
    ),
}
HELD = [(e, kind) for kind, (_t, on, _v) in NESTED.items() for e in on if e in PROFILED]


@sv.transform()
def keep(t):
    return t.select("id", "v")


def _nested(kind: str, *values, start: int = 0, nullable: bool = False) -> pa.Table:
    schema = pa.schema(
        [pa.field("id", INT, nullable=False), pa.field("v", NESTED[kind][0], nullable=nullable)]
    )
    ids = pa.array(range(start, start + len(values)), INT)
    return pa.table([ids, pa.array(values, NESTED[kind][0])], schema=schema)


def _by_id(path) -> list[dict]:
    return sorted(DeltaTable(str(path)).to_pyarrow_table().to_pylist(), key=lambda r: r["id"])


@pytest.mark.parametrize("before", [False, True], ids=["new", "over a nullable column"])
@pytest.mark.parametrize(("engine", "kind"), HELD)
def test_a_nested_column_held_not_null_is_written(tmp_path, monkeypatch, engine, kind, before):
    """#6592: a nested column has no leaf of its own name, and the sink stopped at its first
    write, for want of a count."""
    source, out = tmp_path / "t", tmp_path / "out"
    values = NESTED[kind][2]
    if before:  # by a job that read the column as nullable
        write_deltalake(tmp_path / "old", _nested(kind, *values, nullable=True))
        keep(DeltaSource(str(tmp_path / "old"), name="t")).write(DeltaSink(str(out))).refresh(
            engine=engine
        )
    write_deltalake(source, _nested(kind, *values))
    node = keep(DeltaSource(str(source), name="t")).write(DeltaSink(str(out)))
    with monkeypatch.context() as m, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        no_arrow(m)
        node.refresh(engine=engine)
    rows = _nested(kind, *values).to_pylist()
    assert _by_id(out) == rows
    assert not DeltaTable(str(out)).to_pyarrow_dataset().schema.field("v").nullable
    more = _nested(kind, *values, start=10)
    write_deltalake(source, more, mode="append")
    node.refresh(engine=engine)
    assert _by_id(out) == rows + more.to_pylist()
    DeltaTable(str(source)).delete("id >= 10")
    node.refresh(engine=engine)
    assert _by_id(out) == rows


@pytest.mark.parametrize(("engine", "kind"), HELD)
def test_a_null_in_a_nested_column_held_not_null_is_counted(tmp_path, engine, kind):
    """The check is as strict as for a plain column: the file that the engine writes is read
    where its footer can't say."""
    values = NESTED[kind][2]
    rows = _nested(kind, *values, None, None, nullable=True)
    store = store_for(engine)
    state = store.kept(rows.append_column("__weight", pa.array([1] * len(rows), INT)))
    files = store.write_files(state, rows.schema, str(tmp_path / "w"))
    assert files
    metas = {f: pq.ParquetFile(f).metadata for f in files}
    field = rows.schema.field("v")
    counts = [_file_nulls(f, m, field, file_leaves(m)) for f, m in metas.items()]
    assert sum(n or 0 for n in counts) == 2


def test_only_the_row_groups_that_may_have_one_are_read(tmp_path, monkeypatch):
    path = str(tmp_path / "f.parquet")
    values = [[1], [2], [3], [], None, [4], [5], None]
    rows = pa.table({"v": pa.array(values, pa.list_(INT))})
    pq.write_table(rows, path, row_group_size=2)
    meta, read = pq.ParquetFile(path).metadata, []
    batches = pq.ParquetFile.iter_batches

    def counted(self, *args, row_groups, **kwargs):
        read.append(row_groups)
        return batches(self, *args, row_groups=row_groups, **kwargs)

    monkeypatch.setattr(pq.ParquetFile, "iter_batches", counted)
    assert _file_nulls(path, meta, rows.schema.field("v"), file_leaves(meta)) == 2
    assert read == [[1, 2, 3]]


@pytest.mark.parametrize("engine", PROFILED)
def test_only_the_files_of_the_write_are_read(tmp_path, monkeypatch, engine):
    """The table's earlier files can hold a NULL list, which the write replaces: the check
    reads the files that the engine just wrote, and no other."""
    source, out = tmp_path / "t", tmp_path / "out"
    write_deltalake(out, _nested("list", [1], None, nullable=True))
    earlier = set(DeltaTable(str(out)).file_uris())
    write_deltalake(source, _nested("list", [1], []))
    read = []

    def counted(path, *args):
        read.append(path)
        return _file_nulls(path, *args)

    monkeypatch.setattr("sverify.io._sink._file_nulls", counted)
    node = keep(DeltaSource(str(source), name="t")).write(DeltaSink(str(out)))
    assert node.refresh(engine=engine).writes[0].mode == "overwrite"
    now = {os.path.realpath(f) for f in DeltaTable(str(out)).file_uris()}
    assert {os.path.realpath(f) for f in read} == now
    assert not now & {os.path.realpath(f) for f in earlier}
    assert _by_id(out) == _nested("list", [1], []).to_pylist()


def test_a_leaf_is_its_own_columns(tmp_path):
    """Two leaves can have one path: `a.b` is a column of that name, and a field of `a`."""
    path = str(tmp_path / "f.parquet")
    a = pa.array([{"b": None}, None], pa.struct([("b", INT)]))
    rows = pa.table({"a.b": pa.array([1, 2], INT), "a": a, "c": pa.nulls(2, INT)})
    pq.write_table(rows, path)
    meta = pq.ParquetFile(path).metadata
    schema = rows.schema.append(pa.field("d", INT))
    leaves = file_leaves(meta)
    assert [_file_nulls(path, meta, f, leaves) for f in schema] == [0, 1, 2, None]
    stats = json.loads(footer_stats(path, schema, lambda t: True))
    assert stats["nullCount"] == {"a.b": 0, "c": 2}
    assert (stats["minValues"], stats["maxValues"]) == ({"a.b": 1}, {"a.b": 2})


@pytest.mark.parametrize("native", [True, False], ids=["native", "arrow"])
@pytest.mark.parametrize("later", [False, True], ids=["at first", "by an insert"])
@pytest.mark.parametrize("kind", ["plain", "list", "map"])
def test_a_null_that_breaks_the_sources_word_is_refused(tmp_path, monkeypatch, kind, later, native):
    """The source says that `v` has no NULL, and a file of it has one: no row is committed,
    of a nested column as of a plain one, nor where delta-rs writes the rows."""
    if not native:
        monkeypatch.setattr(DeltaSink, "_write_native", lambda *a: None)
        monkeypatch.setattr(DeltaSink, "_replace_native", lambda *a: None)
    t, values = (INT, [1]) if kind == "plain" else (NESTED[kind][0], NESTED[kind][2])
    source, out = tmp_path / "t", tmp_path / "out"
    # Or the source refuses the NULL that they count.
    no_stats = {"delta.dataSkippingNumIndexedCols": "0"}

    def put(*vs):
        rows = pa.table({"id": pa.array(range(len(vs)), INT), "v": pa.array(vs, t)})
        write_deltalake(source, rows, mode="append", configuration=no_stats)

    put(*values, *([] if later else [None]))
    add_check_unchecked(source, "known", "v IS NOT NULL")
    there = sv.transform(requires={"t": [_.v.notnull()]}, ensures=[_.v.notnull()])
    node = there(lambda t: t.select("id", "v"))(DeltaSource(str(source), name="t"))
    kept = node.write(DeltaSink(str(out)))
    if later:
        kept.refresh(engine="duckdb")
        # By a writer that doesn't check: delta-rs does.
        file = source / "null.parquet"
        pq.write_table(pa.table({"id": pa.array([9], INT), "v": pa.array([None], t)}), file)
        add = {"path": file.name, "partitionValues": {}, "size": file.stat().st_size}
        add |= {"modificationTime": 0, "dataChange": True}
        log = source / "_delta_log" / f"{DeltaTable(str(source)).version() + 1:020}.json"
        log.write_text(json.dumps({"add": add}))
    with pytest.raises(sverify.errors.PostconditionError, match="1 row.s. break"):
        kept.refresh(engine="duckdb")
    assert len(DeltaTable(str(out)).to_pyarrow_table()) == (len(values) if later else 0)
