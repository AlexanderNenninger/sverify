"""Delta and Iceberg sinks written by DuckDB (#173).

When a view keeps its state in DuckDB, its sinks have DuckDB write the
Parquet files and sverify commits them (`sverify.io._engine`). These tests
run the same nodes on DuckDB and on Polars (whose state is Arrow, so its
sinks write through delta-rs and pyiceberg) and compare the sink tables after
every refresh, with the Arrow writers made to fail on the DuckDB run. They
also compare the statistics both writers record."""

import json
import warnings
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _
from pyiceberg.catalog.sql import SqlCatalog

import sverify as sv
import sverify.errors
from _engines import DUCKDB_POLARS
from _zero import zero
from sverify.incremental import snapshot_diff
from sverify.io import DeltaSink, DeltaSource, IcebergSink, IcebergSource, _sink, delta
from sverify.io.delta import file_stats

pytest.importorskip("polars")

CDF = {"delta.enableChangeDataFeed": "true"}
NAN = float("nan")
SCHEMA = pa.schema(
    [
        pa.field("id", pa.int64(), nullable=False),
        pa.field("name", pa.string()),
        pa.field("x", pa.float64()),
        pa.field("day", pa.date32()),
        pa.field("ts", pa.timestamp("us")),
        pa.field("ok", pa.bool_()),
    ]
)


def orders(ids, x=1.5):
    return pa.Table.from_pylist(
        [
            {
                "id": i,
                "name": None if i % 4 == 0 else f"n{i % 3}",
                "x": [x, NAN, -0.0, None, 2.5][i % 5],
                "day": date(2024, 1, 1 + i % 28),
                "ts": datetime(2024, 1, 1, 0, 0, i % 60, 123456),
                "ok": i % 2 == 0,
            }
            for i in ids
        ],
        schema=SCHEMA,
    )


@sv.transform(ensures=[_.x >= 0.0])
def kept(o):
    # Duplicates: rows differ only in `id`, which this drops.
    return o.filter(o.x >= 0.0).select(o.name, o.x, o.day, o.ts, o.ok)


def same(a: pa.Table, b: pa.Table) -> bool:
    return snapshot_diff(a.cast(b.schema), b).num_rows == 0


def no_arrow_writes(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("the sink wrote through Arrow")

    monkeypatch.setattr("sverify.io.delta.write_deltalake", fail)
    monkeypatch.setattr("sverify.io.delta.DeltaSink._merge", fail)
    monkeypatch.setattr("sverify.io.iceberg._dataframe_to_data_files", fail)
    monkeypatch.setattr("sverify.io.iceberg._positions", fail)


def steps_delta(path):
    def append():
        write_deltalake(path, orders(range(20, 30), x=3.5), mode="append")

    def delete():
        DeltaTable(str(path)).delete("id % 3 = 1")

    def update():
        DeltaTable(str(path)).update({"x": "x + 1.0"}, predicate="id < 12")

    def everything():
        DeltaTable(str(path)).delete("id >= 0")

    return [append, delete, update, everything]


def follow(monkeypatch, make_source, make_sink, read_sink, steps):
    """Refresh `kept` over the source with a sink on DuckDB and on Polars,
    through `steps`, and compare the sink tables after each refresh."""
    nodes = {
        engine: kept(make_source()).write(make_sink(engine)) for engine in ("duckdb", "polars")
    }

    def refresh():
        with monkeypatch.context() as m:
            no_arrow_writes(m)
            duck = nodes["duckdb"].refresh(engine="duckdb").writes[0]
        arrow = nodes["polars"].refresh(engine="polars").writes[0]
        assert (duck.inserts, duck.deletes) == (arrow.inserts, arrow.deletes)
        got, want = read_sink("duckdb"), read_sink("polars")
        assert got.num_rows == want.num_rows and same(got, want)
        assert same(got, nodes["duckdb"].to_arrow())
        return duck

    writes = [refresh()]
    for step in steps:
        step()
        writes.append(refresh())
    # Exactly once: the same state is not written again.
    with monkeypatch.context() as m:
        no_arrow_writes(m)
        assert nodes["duckdb"].refresh(engine="duckdb").writes[0].mode == "skipped"
    return writes


def test_delta_sinks_written_by_duckdb(tmp_path, monkeypatch):
    path = tmp_path / "orders"
    write_deltalake(path, orders(range(20)), configuration=CDF)
    writes = follow(
        monkeypatch,
        lambda: DeltaSource(str(path)),
        lambda engine: DeltaSink(str(tmp_path / f"kept_{engine}")),
        lambda engine: DeltaTable(str(tmp_path / f"kept_{engine}")).to_pyarrow_table(),
        steps_delta(path),
    )
    assert [w.mode for w in writes] == ["created"] + ["merge"] * 4
    # The constraint the node proves, added before the rows.
    sink = DeltaSource(str(tmp_path / "kept_duckdb"))
    contract = sink.contract()
    assert contract is not None and list(contract.checks.values()) == ["x >= 0.0"]
    assert "delta.constraints.sverify_1" in sink.table().metadata().configuration


def add_check_unchecked(path, name, sql):
    """Append a commit that adds a CHECK constraint without checking the rows
    already there, as a writer that skips the check would (#3122)."""
    log = path / "_delta_log"
    commits = sorted(log.glob("*.json"))
    meta, protocol = {}, {}
    for c in commits:
        for line in c.read_text().splitlines():
            action = json.loads(line)
            meta = action.get("metaData", meta)
            protocol = action.get("protocol", protocol)
    meta["configuration"][f"delta.constraints.{name}"] = sql
    protocol = {**protocol, "minWriterVersion": max(3, protocol["minWriterVersion"])}
    actions = [
        {"commitInfo": {"timestamp": 0, "operation": "ADD CONSTRAINT", "operationParameters": {}}},
        {"protocol": protocol},
        {"metaData": meta},
    ]
    (log / f"{len(commits):020d}.json").write_text("\n".join(map(json.dumps, actions)) + "\n")


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_delta_sink_commits_no_row_that_breaks_its_constraints(tmp_path, monkeypatch, engine):
    """A source whose files break its own CHECK constraint discharges the
    precondition, so the node's guarantee is proved over rows that break it.
    The sink checks the rows against the constraint it would add and commits
    none of them, whether DuckDB writes the files or delta-rs does (#3122,
    the table-constraints corpus's `delta/payments_check_violated`)."""
    src = tmp_path / "payments"
    rows = pa.table({"id": [1, 2, 3], "amount": [100, 250, -700]})
    write_deltalake(src, rows)
    add_check_unchecked(src, "non_negative", "amount >= 0")

    @sv.transform(requires={"payments": [_.amount >= 0]}, ensures=[_.amount >= 0])
    def paid(payments):
        return payments.select("id", "amount")

    sink = tmp_path / "paid"
    node = paid(DeltaSource(str(src), name="payments")).write(DeltaSink(str(sink)))
    # Neither engine's rows reach the table: on Polars, whose store writes no
    # files, the default engine's writer checks them first (ruling 514, R1),
    # and not only delta-rs after its write.
    monkeypatch.setenv("SVERIFY_ENGINE", "duckdb")
    with monkeypatch.context() as m, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        no_arrow_writes(m)
        with pytest.raises(sverify.errors.PostconditionError, match="1 row.s. break amount >= 0"):
            node.refresh(engine=engine)
    assert DeltaTable(str(sink)).to_pyarrow_table().num_rows == 0


def add_file_unchecked(path, rows):
    """Append `rows` in a commit without the CHECK constraints, as
    `add_check_unchecked` adds one."""
    log = path / "_delta_log"
    pq.write_table(rows, path / "bad.parquet")
    add = {
        "path": "bad.parquet",
        "partitionValues": {},
        "size": (path / "bad.parquet").stat().st_size,
        "modificationTime": 0,
        "dataChange": True,
    }
    commit = log / f"{len(list(log.glob('*.json'))):020d}.json"
    commit.write_text(json.dumps({"add": add}) + "\n")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("when", ["first", "replaced", "changed", "changed through Arrow"])
def test_an_iceberg_sink_commits_no_row_that_breaks_a_promise(tmp_path, monkeypatch, when, engine):
    """#5768: the source's CHECK constraint proves `x > 0`, and its files break it.
    The sink promised it of every row and stored them."""
    catalog = SqlCatalog(
        "test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{tmp_path}/warehouse"
    )
    catalog.create_namespace("db")
    path = tmp_path / "t"
    write_deltalake(path, pa.table({"x": pa.array([1, 2], pa.int64())}))
    add_check_unchecked(path, "positive", "x > 0")

    def job():
        node = sv.transform(requires={"t": [_.x > 0]}, ensures=[_.x > 0])(lambda t: t.select("x"))
        return node(DeltaSource(str(path), name="t")).write(IcebergSink(catalog, "db.out"))

    node = job()
    if when != "first":
        node.refresh(engine=engine)
    if when == "replaced":
        table = catalog.load_table("db.out")
        table.overwrite(pa.table({"x": [5]}, table.schema().as_arrow()))
        node = job()
    if when == "changed through Arrow":
        monkeypatch.setattr(IcebergSink, "_write_native", lambda *_a: None)
    before = [] if when == "first" else _held(catalog)
    add_file_unchecked(path, pa.table({"x": pa.array([-1], pa.int64())}))
    for _again in range(2):
        with pytest.raises(sverify.errors.PostconditionError, match="1 row.s. break x > 0"):
            node.refresh(engine=engine)
    assert _held(catalog) == before


def _held(catalog):
    if not catalog.table_exists("db.out"):
        return []
    return sorted(catalog.load_table("db.out").scan().to_arrow()["x"].to_pylist())


def test_a_promise_no_engine_reads_as_sql_is_checked_by_its_plan(tmp_path, monkeypatch):
    """#5768: `breaking_rows` gave None, and the Arrow path took it for no broken row."""
    path = tmp_path / "t"
    write_deltalake(path, pa.table({"x": pa.array([1, -1], pa.int64())}))
    add_check_unchecked(path, "positive", "x > 0")
    for module in (_sink, delta):
        monkeypatch.setattr(module, "breaking_rows", lambda *_a: None, raising=False)
    monkeypatch.setattr(DeltaSink, "_replace_native", lambda *_a: None)
    node = sv.transform(requires={"t": [_.x > 0]}, ensures=[_.x > 0])(lambda t: t.select("x"))
    out = tmp_path / "out"
    kept = node(DeltaSource(str(path), name="t")).write(DeltaSink(str(out)))
    with pytest.raises(sverify.errors.PostconditionError, match="1 row.s. break x > 0"):
        kept.refresh()
    assert DeltaTable(str(out)).to_pyarrow_table().num_rows == 0


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_delta_sink_refuses_a_constraint_delta_rs_would_misread(tmp_path, monkeypatch, engine):
    """delta-rs 1.6 stores a decimal literal without its scale, so
    `price >= 1.50` on a decimal(12, 2) column becomes `price >= 150` (DL-6).
    The sink refuses the constraint before it writes a row, rather than
    promise the wrong condition or have delta-rs refuse rows that meet it."""
    src = tmp_path / "prices"
    prices = pa.array([Decimal("2.00"), Decimal("3.00")], pa.decimal128(12, 2))
    write_deltalake(src, pa.table({"id": [1, 2], "price": prices}))

    @sv.transform(ensures=[_.price >= Decimal("1.50")])
    def kept_prices(prices):
        return prices.filter(prices.price >= Decimal("1.50"))

    sink = tmp_path / "kept"
    node = kept_prices(DeltaSource(str(src), name="prices")).write(DeltaSink(str(sink)))
    with monkeypatch.context() as m, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if engine == "duckdb":
            no_arrow_writes(m)
        with pytest.raises(sverify.errors.UnsupportedError, match="DL-6"):
            node.refresh(engine=engine)
    table = DeltaTable(str(sink))
    assert table.to_pyarrow_table().num_rows == 0
    assert not any(k.startswith("delta.constraints.") for k in table.metadata().configuration)


def test_a_refused_constraint_leaves_the_tables_constraints_as_they_were(tmp_path):
    """The sink drops a constraint its new contract no longer proves only once it has
    accepted the new ones: a refusal writes nothing, and takes nothing off the table
    either (#5767)."""
    src = tmp_path / "prices"
    prices = pa.array([Decimal("2.00"), Decimal("3.00")], pa.decimal128(12, 2))
    write_deltalake(src, pa.table({"id": [1, 2], "price": prices}))

    @sv.transform(ensures=[_.id >= 1])
    def first(prices):
        return prices.filter(prices.id >= 1)

    @sv.transform(ensures=[_.price >= Decimal("1.50")])
    def second(prices):
        return prices.filter(prices.price >= Decimal("1.50"))

    sink = str(tmp_path / "kept")
    first(DeltaSource(str(src), name="prices")).write(DeltaSink(sink)).refresh()

    def constraints():
        return {
            k: v
            for k, v in DeltaTable(sink).metadata().configuration.items()
            if k.startswith("delta.constraints.")
        }

    before = constraints()
    assert before, "the first contract's CHECK is on the table"
    version = DeltaTable(sink).version()
    node = second(DeltaSource(str(src), name="prices")).write(DeltaSink(sink))
    with pytest.raises(sverify.errors.UnsupportedError, match="DL-6"):
        node.refresh()
    assert constraints() == before
    assert DeltaTable(sink).version() == version


@pytest.mark.parametrize("path", ["files", "arrow"])
@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_rows_that_break_a_new_constraint_leave_the_old_ones(tmp_path, monkeypatch, engine, path):
    """#5767: the sink dropped the old CHECK before it looked at the rows. The old job
    finds its state in the table and skips, so it never put the CHECK back."""
    bad, good, sink = str(tmp_path / "bad"), str(tmp_path / "good"), str(tmp_path / "paid")
    write_deltalake(bad, pa.table({"id": [1, 2], "amount": [100, -7]}))
    add_check_unchecked(tmp_path / "bad", "non_negative", "amount >= 0")
    write_deltalake(good, pa.table({"id": [1, 2], "amount": [100, 7]}))
    DeltaTable(good).alter.add_constraint({"non_negative": "amount >= 0"})
    # Its writer checks the rows for Polars, whose store has none (ruling 514, R1).
    monkeypatch.setenv("SVERIFY_ENGINE", "duckdb")
    if path == "arrow":
        monkeypatch.setattr(DeltaSink, "_replace_native", lambda *_a: None)

    @sv.transform(ensures=[_.id >= 1])
    def old(payments):
        return payments.filter(payments.id >= 1)

    @sv.transform(requires={"payments": [_.amount >= 0]}, ensures=[_.amount >= 0])
    def new(payments):
        return payments.select("id", "amount")

    def run(job, source):
        node = job(DeltaSource(source, name="payments")).write(DeltaSink(sink))
        return node.refresh(engine=engine)

    def held():
        t = DeltaTable(sink)
        checks = {
            v for k, v in t.metadata().configuration.items() if k.startswith("delta.constraints.")
        }
        return t.version(), checks, sorted(t.to_pyarrow_table()["amount"].to_pylist())

    run(old, bad)
    before = held()
    assert before[1:] == ({"id >= 1"}, [-7, 100])
    with pytest.raises(sverify.errors.PostconditionError, match="nothing was committed"):
        run(new, bad)
    assert held() == before
    assert [w.mode for w in run(old, bad).writes] == ["skipped"]
    assert held() == before
    run(new, good)  # the rows meet it: the old CHECK goes, and the new one is there
    assert held()[1:] == ({"amount >= 0"}, [7, 100])


def test_a_node_reads_a_duckdb_written_delta_sink(tmp_path):
    """The change feed of the commits DuckDB's files make (files rewritten
    and added, without CDC files) is the change, net."""
    path = tmp_path / "orders"
    write_deltalake(path, orders(range(20)), configuration=CDF)
    node = kept(DeltaSource(str(path))).write(DeltaSink(str(tmp_path / "kept")))
    node.refresh()
    down = DeltaSource(str(tmp_path / "kept")).pipe(lambda t: t.select(t.name, t.x))
    down.refresh()
    for step in steps_delta(path):
        step()
        node.refresh()
        report = down.refresh()[down.name].report
        assert report is not None
        [s] = report.sources
        assert s.mode == "change_feed"
        assert sorted(repr(zero(r)) for r in down.to_arrow().to_pylist()) == sorted(
            repr(zero(r)) for r in node.to_arrow().select(["name", "x"]).to_pylist()
        )


def test_delta_statistics_as_delta_rs_writes_them(tmp_path):
    rows = orders(range(30))
    write_deltalake(tmp_path / "rs", rows)
    node = sv.transform()(lambda o: o.select(*SCHEMA.names))(
        DeltaSource(str(tmp_path / "rs"), name="o")
    ).write(DeltaSink(str(tmp_path / "duck")))
    node.refresh(engine="duckdb")
    [rs] = file_stats(DeltaTable(str(tmp_path / "rs"))).values()
    [duck] = file_stats(DeltaTable(str(tmp_path / "duck"))).values()
    # The bounds are the footer's, and DuckDB's writer records none for a
    # double column that holds a NaN (`duckdb-parquet-writer`, ruling 449).
    assert duck["x"] == replace(rs["x"], lo=None, hi=None)
    assert {c: s for c, s in duck.items() if c != "x"} == {c: s for c, s in rs.items() if c != "x"}


def test_delta_decimals_and_empty_writes(tmp_path):
    path = tmp_path / "o"
    rows = pa.table({"id": [1, 2], "price": pa.array([Decimal("1.25"), None], pa.decimal128(9, 2))})
    write_deltalake(path, rows, configuration=CDF)
    node = (
        DeltaSource(str(path))
        .pipe(lambda o: o.filter(o.id > 5))
        .write(DeltaSink(str(tmp_path / "s")))
    )
    assert node.refresh(engine="duckdb").writes[0].inserts == 0
    write_deltalake(
        path, pa.table({"id": [7], "price": rows.column("price").slice(0, 1)}), mode="append"
    )
    assert node.refresh(engine="duckdb").writes[0].inserts == 1
    got = DeltaTable(str(tmp_path / "s")).to_pyarrow_table().to_pylist()
    assert got == [{"id": 7, "price": Decimal("1.25")}]


# -- Iceberg -------------------------------------------------------------------


@pytest.fixture
def catalog(tmp_path):
    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    return cat


def test_iceberg_sinks_written_by_duckdb(monkeypatch, catalog):
    t = catalog.create_table("db.orders", schema=SCHEMA)
    t.append(orders(range(20)))

    def append():
        catalog.load_table("db.orders").append(orders(range(20, 30), x=3.5))

    def delete():
        catalog.load_table("db.orders").delete("id >= 25")

    def everything():
        catalog.load_table("db.orders").delete("id >= 0")

    writes = follow(
        monkeypatch,
        lambda: IcebergSource(catalog, "db.orders"),
        lambda engine: IcebergSink(catalog, f"db.kept_{engine}"),
        lambda engine: catalog.load_table(f"db.kept_{engine}").scan().to_arrow(),
        [append, delete, everything],
    )
    assert [w.mode for w in writes] == ["created", "append", "row_level", "row_level"]


def test_iceberg_statistics_as_pyiceberg_writes_them(catalog):
    from sverify.io.iceberg import _live_files, _stats

    t = catalog.create_table("db.rs", schema=SCHEMA)
    t.append(orders(range(30)))
    node = IcebergSource(catalog, "db.rs").pipe(lambda o: o.select(*SCHEMA.names))
    node = node.write(IcebergSink(catalog, "db.duck"))
    node.refresh(engine="duckdb")

    def stats(name):
        t = catalog.load_table(name)
        [entry] = _live_files(t, t.current_snapshot())
        return _stats(entry, SCHEMA.names)

    duck, rs = stats("db.duck"), stats("db.rs")
    # DuckDB's footer has no bounds for a double column with a NaN, and a
    # sink takes no others (`duckdb-parquet-writer`, ruling 449).
    assert duck["x"] == replace(rs["x"], lo=None, hi=None)
    assert {c: s for c, s in duck.items() if c != "x"} == {c: s for c, s in rs.items() if c != "x"}


def test_a_node_reads_a_duckdb_written_iceberg_sink(catalog):
    t = catalog.create_table("db.orders", schema=SCHEMA)
    t.append(orders(range(20)))
    node = kept(IcebergSource(catalog, "db.orders")).write(IcebergSink(catalog, "db.kept"))
    node.refresh()
    down = IcebergSource(catalog, "db.kept").pipe(lambda k: k.select(k.name, k.x))
    down.refresh()
    catalog.load_table("db.orders").delete("id IN (1, 4, 7, 10, 13, 16, 19)")
    node.refresh()
    down.refresh(audit=True)
    assert sorted(map(repr, down.to_arrow().to_pylist())) == sorted(
        map(repr, node.to_arrow().select(["name", "x"]).to_pylist())
    )


def test_constraints_compare_numbers_by_value():
    """Delta stores `x >= 0.0` as `x >= 0`: the sink's own constraint."""
    from sverify.io.delta import _same_sql

    assert _same_sql("x >= 0.0", "x >= 0")
    assert _same_sql("(x IS NULL) OR (x > 1.50)", "x IS NULL OR x > 1.5")
    assert not _same_sql("x >= 0.5", "x >= 0")
    assert _same_sql("x > '1.50'::decimal(12, 2)", "x > 1.5")
    # A cast that can round is not the number it casts (#4354, T23).
    assert not _same_sql("x > CAST('16777217' AS REAL)", "x > 16777217")
    assert not _same_sql("x > CAST('0.125' AS DECIMAL(3, 2))", "x > 0.125")
    assert not _same_sql("x > CAST('123.5' AS DECIMAL(3, 1))", "x > 123.5")
    # On a NOT NULL column Delta drops the `IS NULL` disjunct (#2377).
    assert _same_sql("(x IS NULL) OR (x >= 0)", "x >= 0", ["x"])
    assert not _same_sql("(x IS NULL) OR (x >= 0)", "x >= 0")
    assert not _same_sql("(y IS NULL) OR (x >= 0)", "x >= 0", ["x"])
    # Delta normalises BETWEEN and the side a comparison faces (#439, #487).
    assert _same_sql("x BETWEEN 0 AND 10", "x >= 0 AND x <= 10")
    assert _same_sql("hi >= lo", "lo <= hi")
    assert _same_sql("hi > lo", "lo < hi")
    assert _same_sql("a = b", "b = a")
    assert not _same_sql("hi >= lo", "hi <= lo")
    assert not _same_sql("x BETWEEN 0 AND 10", "x >= 0 AND x <= 11")
