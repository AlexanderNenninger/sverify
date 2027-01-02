"""Ruling 660 (#6500): a new sink's integer and float columns have the types that the node's
report gives, on every engine, and a column that a table holds keeps its own."""

import datetime as dt
import warnings
from decimal import Decimal
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.contracts import provenance
from sverify.engines import UnsupportedError
from sverify.errors import PreconditionError
from sverify.io import Changes, Sink, SinkChange, StaticSource, sink_from
from sverify.io import _sink as sinks

pytest.importorskip("deltalake")

NOW = dt.datetime(2026, 1, 2, 3, 4, 5, 678901)
SCHEMA = pa.schema(
    {
        "id": pa.int64(),
        "a": pa.int16(),
        "b": pa.int32(),
        "f": pa.float32(),
        "g": pa.float64(),
        "d": pa.decimal128(5, 2),
        "s": pa.string(),
        "o": pa.bool_(),
        "y": pa.date32(),
        "ts": pa.timestamp("us"),
        "tz": pa.timestamp("us", "UTC"),
        "l": pa.list_(pa.int16()),
    }
)
#: Each computed column with the type its report gives; an engine alone gives others.
COMPUTED = {
    "CAST(a AS INTEGER)": pa.int32(),
    "1::SMALLINT": pa.int16(),
    "CAST(CASE WHEN id > 1 THEN 1 ELSE 0 END AS INTEGER)": pa.int32(),
    "COALESCE(a, a)": pa.int64(),
    "GREATEST(a, a)": pa.int64(),
}
QUERY = (
    f"SELECT {', '.join(SCHEMA.names)}, "
    f"{', '.join(f'{e} AS c{i}' for i, e in enumerate(COMPUTED))} FROM t"
)
TYPES = dict(zip(SCHEMA.names, SCHEMA.types, strict=True)) | {
    f"c{i}": t for i, t in enumerate(COMPUTED.values())
}


def _rows(*ids: int, f: float = 0.1) -> pa.Table:
    """A row an id, and NULLs for an even one."""

    def row(i: int) -> dict[str, Any]:
        full = {"a": i, "b": 10 * i, "f": f, "g": 0.1, "d": Decimal("1.25"), "s": "x", "o": True}
        full |= {"y": NOW.date(), "ts": NOW, "tz": NOW.replace(tzinfo=dt.UTC), "l": [i, None]}
        return {"id": i} | (full if i % 2 else dict.fromkeys(full))

    return pa.Table.from_pylist([row(i) for i in ids], schema=SCHEMA)


def _written(kind: str) -> tuple[str, dict[str, pa.DataType]]:
    """The query and the types of its columns. A delete replaces an Iceberg table that has a
    list, and no stored row is then compared: `test_sink_kept_type` has that list."""
    if kind == "delta":
        return QUERY, TYPES
    return QUERY.replace(", l,", ","), {c: t for c, t in TYPES.items() if c != "l"}


def _on(engine: str) -> Any:
    pytest.importorskip(f"sverify_{engine}")
    if engine != "spark":
        return engine
    from spark_session import session

    return session()  # skips without pyspark or a JVM


def _sink(kind: str, tmp_path, name: str = "o"):
    """A sink over one table, and what reads the table."""
    if kind == "delta":
        from deltalake import DeltaTable

        from sverify.io import DeltaSink

        uri = str(tmp_path / name)

        def read() -> pa.Table:
            return pa.table(DeltaTable(uri).to_pyarrow_table())

        return lambda: DeltaSink(uri, name=name), read
    pytest.importorskip("pyiceberg")
    from pyiceberg.catalog.sql import SqlCatalog

    from sverify.io import IcebergSink

    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace_if_not_exists("db")
    table = f"db.{name}"
    return lambda: IcebergSink(cat, table), lambda: cat.load_table(table).scan().to_arrow()


def _plain(t: pa.DataType, kind: str = "delta") -> pa.DataType:
    """`t` without what a reader of Arrow may choose, as the table format holds it."""
    if pa.types.is_struct(t):
        return pa.struct([pa.field(f.name, _plain(f.type, kind)) for f in t])
    if pa.types.is_map(t):
        return pa.map_(_plain(t.key_type, kind), _plain(t.item_type, kind))
    if pa.types.is_list(t) or pa.types.is_large_list(t):
        return pa.list_(pa.field("item", _plain(t.value_type, kind)))
    if pa.types.is_large_string(t):
        return pa.string()
    return pa.int32() if kind == "iceberg" and t in (pa.int8(), pa.int16()) else t


def _types(table: pa.Table) -> dict[str, pa.DataType]:
    return {f.name: _plain(f.type) for f in table.schema}


def _plan(sink: Any) -> str:
    """The digest of the plan that the table records."""
    contract = sink.contract()
    assert contract is not None
    return contract.plan


def _sorted(table: pa.Table) -> list[dict[str, Any]]:
    return sorted(table.to_pylist(), key=lambda r: r["id"])


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("kind", ["delta", "iceberg"])
def test_a_new_table_has_the_reports_types_and_keeps_them(kind, engine, tmp_path):
    """One list of types for the three engines. An insert, a delete, an update of a row and a
    restart find the stored rows, each audited."""
    on = _on(engine)
    sink, read = _sink(kind, tmp_path)
    src = StaticSource(_rows(1, 2, 3), name="t")
    query, types = _written(kind)
    want = {c: _plain(t, kind) for c, t in types.items()}
    node = src.pipe(sv.sql(query, name="t")).write(sink())
    node.refresh(engine=on)
    first = _sorted(read())
    assert _types(read()) == want
    tenth = pa.scalar(0.1, pa.float32()).as_py()
    assert [r["f"] for r in first] == [tenth, None, tenth]
    for i, change in enumerate(
        (
            Changes(inserts=_rows(4, 5)),
            Changes(deletes=_rows(1)),
            Changes(deletes=_rows(3), inserts=_rows(3, f=0.7)),
            Changes(deletes=_rows(2, 5)),
        )
    ):
        if i == 2:  # a job started again
            node = src.pipe(sv.sql(query, name="t")).write(sink())
            assert "already committed" in str(node.refresh(engine=on))
        src.apply(change)
        report = str(node.refresh(engine=on, audit=True))
        assert "overwrite" not in report
        assert _types(read()) == want
    fresh = src.pipe(sv.sql(query, name="t"))
    fresh.refresh(engine=on)
    assert _sorted(read()) == _sorted(fresh.to_arrow().cast(read().schema))


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("kind", ["delta", "iceberg"])
def test_a_table_with_the_engines_types_keeps_them(kind, engine, tmp_path, monkeypatch):
    """As 0.13.0 stored it: a batch, a restart and a recomputation leave the types and the
    digest of the plan."""
    on = _on(engine)
    sink, read = _sink(kind, tmp_path)
    query, reported = _written(kind)
    src = StaticSource(_rows(1, 2, 3), name="t")
    with monkeypatch.context() as before:
        before.setattr(sinks, "sink_types", lambda stored, engine, reported: engine)
        src.pipe(sv.sql(query, name="t")).write(sink()).refresh(engine=on)
    types, plan = _types(read()), _plan(sink())
    assert types != {c: _plain(t, kind) for c, t in reported.items()}
    node = src.pipe(sv.sql(query, name="t")).write(sink())
    assert "overwrite" not in str(node.refresh(engine=on))
    src.apply(Changes(inserts=_rows(5), deletes=_rows(1)))
    assert "overwrite" not in str(node.refresh(engine=on, audit=True))
    assert (_types(read()), _plan(sink())) == (types, plan)
    again = src.pipe(sv.sql(f"{query} WHERE id > 0", name="t")).write(sink())
    assert "overwrite" in str(again.refresh(engine=on))
    assert _types(read()) == types
    assert [r["id"] for r in _sorted(read())] == [2, 3, 5]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("kind", ["delta", "iceberg"])
@pytest.mark.parametrize(
    "query",
    [
        "SELECT id, f FROM t WHERE f > 0.05",
        "SELECT id, max(f) AS top FROM t WHERE f > 0.05 GROUP BY id",
    ],
)
def test_a_float_that_is_never_null_is_stored(query, kind, engine, tmp_path):
    """Iceberg refuses a file whose required column is optional: the check that a value fits a
    FLOAT must not hide that the column holds no NULL."""
    on = _on(engine)
    sink, read = _sink(kind, tmp_path)
    src = StaticSource(_rows(1, 2, 3), name="t")
    node = src.pipe(sv.sql(query, name="t")).write(sink())
    node.refresh(engine=on)
    key, value = read().schema.names
    assert _types(read()) == {key: pa.int64(), value: pa.float32()}
    contract = sink().contract()
    assert contract is not None and list(contract.not_null) == [value]
    src.apply(Changes(deletes=_rows(1), inserts=_rows(5)))
    assert "overwrite" not in str(node.refresh(engine=on, audit=True))
    assert [r["id"] for r in _sorted(read())] == [3, 5]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_column_new_to_a_table_has_the_reports_type(engine, tmp_path):
    on = _on(engine)
    sink, read = _sink("delta", tmp_path)
    src = StaticSource(_rows(1, 2), name="t")
    src.pipe(sv.sql("SELECT id FROM t", name="t")).write(sink()).refresh(engine=on)
    query = "SELECT id, b, f, COALESCE(a, a) AS c FROM t"
    src.pipe(sv.sql(query, name="t")).write(sink()).refresh(engine=on)
    want = {"id": pa.int64(), "b": pa.int32(), "f": pa.float32(), "c": pa.int64()}
    assert _types(read()) == want


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(
    "column, narrow", [("g", pa.float32()), ("id", pa.int16())], ids=["float", "int"]
)
@pytest.mark.parametrize("rows", [2, 1])
def test_a_value_that_the_type_does_not_hold_raises(
    column, narrow, rows, engine, tmp_path, monkeypatch
):
    """No report should state such a type. Were one to, no value is rounded or wrapped, neither
    as an engine writes the files nor from an Arrow table."""
    on = _on(engine)
    sink, _read = _sink("delta", tmp_path)

    def wrong(stored, engine, reported):
        return pa.schema([f.with_type(narrow) if f.name == column else f for f in engine])

    ids = [2, 2**40 + 1][-rows:]
    table = pa.table({"id": pa.array(ids, pa.int64()), "g": pa.array([None, 0.1][-rows:])})
    node = StaticSource(table, name="t").pipe(sv.sql("SELECT id, g FROM t", name="t"))
    monkeypatch.setattr(sinks, "sink_types", wrong)
    with pytest.raises(Exception, match="(?i)not fit|out of (range|bounds)|overflow|conversion"):
        node.write(sink()).refresh(engine=on)
    contract = sink().contract()
    assert contract is None or contract.epoch == 0


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("kind", ["delta", "iceberg"])
def test_a_cast_list_is_stored_as_a_cast_number_is(kind, engine, tmp_path):
    """Ruling 675 B5: an explicit cast gives the stored type, in a list as by itself. A cast
    of a list to another narrow type is refused: its elements have no known range."""
    on = _on(engine)
    sink, read = _sink(kind, tmp_path)
    table = pa.table({"id": pa.array([1, 2], pa.int64()), "b": pa.array([-128, None], pa.int8())})
    query = (
        "SELECT id, CAST(b AS TINYINT) AS n, CAST([b] AS TINYINT[]) AS l, "
        "CAST(b AS BIGINT) AS m, CAST([b] AS BIGINT[]) AS k FROM t"
    )
    StaticSource(table, name="t").pipe(sv.sql(query, name="t")).write(sink()).refresh(engine=on)
    tiny, big = _plain(pa.int8(), kind), pa.int64()
    want = {"id": big, "n": tiny, "l": pa.list_(tiny), "m": big, "k": pa.list_(big)}
    assert _types(read()) == {c: _plain(t) for c, t in want.items()}
    got = [(r["n"], r["l"], r["m"], r["k"]) for r in _sorted(read())]
    assert got == [(-128, [-128], -128, [-128]), (None, [None], None, [None])]


FLOATS, SMALL_INTS = pa.list_(pa.float32()), pa.list_(pa.int16())
PAIR = pa.struct({"x": pa.float32(), "n": pa.int16()})
#: Nested columns and a value of each; the engines that store such a column (#94).
NESTED: dict[str, tuple[pa.DataType, Any, tuple[str, ...]]] = {
    "floats": (FLOATS, [0.1, None], ("duckdb", "polars", "spark")),
    "lists of floats": (pa.list_(FLOATS), [[0.1], None, []], ("duckdb", "polars", "spark")),
    "small integers": (SMALL_INTS, [1, None], ("duckdb", "polars", "spark")),
    "pair": (PAIR, {"x": 0.1, "n": None}, ("polars",)),
    "struct of floats": (pa.struct({"l": FLOATS}), {"l": [0.1, None]}, ("polars",)),
    "pairs": (pa.list_(PAIR), [{"x": 0.1, "n": 1}, None], ("polars",)),
    "map": (pa.map_(pa.string(), pa.float32()), [("a", 0.1)], ("duckdb", "polars")),
}
#: pyiceberg would change the values of a list of structs, and a delete finds no nested row.
STORED = [
    pytest.param(name, kind, engine, id=f"{name}-{kind}-{engine}")
    for name, (_, _, engines) in NESTED.items()
    for kind in ("delta", "iceberg")
    for engine in PROFILED
    if engine in engines and (name, kind) != ("pairs", "iceberg")
]


def _nested(name: str, *ids: int) -> pa.Table:
    t, value, _ = NESTED[name]
    return pa.table({"id": pa.array(ids, pa.int64()), "c": pa.array([value, None][: len(ids)], t)})


@pytest.mark.parametrize("name, kind, engine", STORED)
def test_numbers_inside_a_new_nested_column_have_the_reports_types(name, kind, engine, tmp_path):
    """As a column of their own does (ruling 660, amendment A). An insert and a restart find
    the stored rows, each audited, and a table with the engine's own types keeps those."""
    on = _on(engine)
    sink, read = _sink(kind, tmp_path)
    src = StaticSource(_nested(name, 1, 2), name="t")

    def job() -> Any:
        return src.pipe(sv.sql("SELECT id, c FROM t", name="t")).write(sink())

    job().refresh(engine=on)
    want = {"id": pa.int64(), "c": _plain(NESTED[name][0], kind)}
    assert _types(read()) == want
    again = job()  # started again before the source changes, whose old rows it doesn't keep
    assert "already committed" in str(again.refresh(engine=on))
    src.apply(Changes(inserts=_nested(name, 3)))
    assert "overwrite" not in str(again.refresh(engine=on, audit=True))
    assert _types(read()) == want
    value = _nested(name, 1)["c"].to_pylist()[0]
    assert [r["c"] for r in _sorted(read())] == [value, None, value]


@pytest.mark.parametrize("name, kind, engine", STORED)
def test_a_nested_column_of_the_engines_types_keeps_them(name, kind, engine, tmp_path, monkeypatch):
    on = _on(engine)
    sink, read = _sink(kind, tmp_path)
    src = StaticSource(_nested(name, 1, 2), name="t")

    def job() -> Any:
        return src.pipe(sv.sql("SELECT id, c FROM t", name="t")).write(sink())

    with monkeypatch.context() as before:
        before.setattr(sinks, "sink_types", lambda stored, engine, reported: engine)
        job().refresh(engine=on)
    types, plan = _types(read()), _plan(sink())
    again = job()  # started again before the source changes, whose old rows it doesn't keep
    assert "already committed" in str(again.refresh(engine=on))
    src.apply(Changes(inserts=_nested(name, 3)))
    assert "overwrite" not in str(again.refresh(engine=on, audit=True))
    assert (_types(read()), _plan(sink())) == (types, plan)
    assert read().num_rows == 3


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(
    "t, narrow, value, fits, engines",
    [
        (pa.list_(pa.float64()), FLOATS, [None, 0.1], [0.5, float("nan")], PROFILED),
        (pa.list_(pa.int64()), SMALL_INTS, [70_000], [7, None], PROFILED),
        (
            pa.struct({"x": pa.float64(), "n": pa.int64()}),
            PAIR,
            {"x": 0.1, "n": 1},
            {"x": float("nan"), "n": None},
            ["polars"],
        ),
        (
            pa.struct({"x": pa.float64(), "n": pa.int64()}),
            PAIR,
            {"x": 0.5, "n": 70_000},
            {"x": None, "n": 1},
            ["polars"],
        ),
        (
            pa.map_(pa.string(), pa.float64()),
            pa.map_(pa.string(), pa.float32()),
            [("a", 0.1)],
            [("a", 0.5)],
            ["duckdb", "polars"],
        ),
    ],
    ids=["list-float", "list-int", "struct-float", "struct-int", "map-float"],
)
def test_a_value_that_a_nested_type_does_not_hold_raises(
    t, narrow, value, fits, engines, engine, tmp_path, monkeypatch
):
    if engine not in engines:
        pytest.skip(f"{engine} stores no such column")
    on = _on(engine)

    def wrong(stored, engine, reported):
        return pa.schema([f.with_type(narrow) if f.name == "c" else f for f in engine])

    monkeypatch.setattr(sinks, "sink_types", wrong)

    def write(name: str, *values: Any) -> Any:
        sink, read = _sink("delta", tmp_path, name)
        rows = pa.table({"id": range(len(values)), "c": pa.array(values, t)})
        node = StaticSource(rows, name="t").pipe(sv.sql("SELECT id, c FROM t", name="t"))
        node.write(sink()).refresh(engine=on)
        return read()

    stored = write("held", fits, None)
    assert _types(stored)["c"] == _plain(narrow)
    assert repr([r["c"] for r in _sorted(stored)]) == repr([fits, None])  # NaN isn't itself
    with pytest.raises(Exception, match="(?i)not fit|out of (range|bounds)|overflow|conver"):
        write("lost", fits, None, value)


@pytest.mark.backend("spark")
@pytest.mark.parametrize("listed", [False, True], ids=["map", "list of maps"])
def test_spark_refuses_a_map_before_it_writes(listed, tmp_path):
    """In sverify's words, not by Spark's analysis error (ruling 660, amendment B)."""
    on = _on("spark")
    t = pa.map_(pa.string(), pa.float32())
    t, value = (pa.list_(t), [[("a", 0.1)]]) if listed else (t, [("a", 0.1)])
    rows = pa.table({"id": pa.array([1], pa.int64()), "c": pa.array([value], t)})
    sink, _ = _sink("delta", tmp_path)
    node = StaticSource(rows, name="t").pipe(sv.sql("SELECT id, c FROM t", name="t")).write(sink())
    with pytest.raises(UnsupportedError, match="map"):
        node.refresh(engine=on)
    assert not list(tmp_path.rglob("*.parquet"))


def test_a_nested_type_follows_the_report_number_by_number():
    """The rule on types alone: a new column, and one that the table holds."""
    import ibis.expr.datatypes as ibis_types

    def types(held: Any, given: pa.DataType, want: pa.DataType) -> pa.DataType:
        reported = {"c": ibis_types.DataType.from_pyarrow(want)}
        stored = None if held is None else pa.schema({"c": held})
        return sinks.sink_types(stored, pa.schema({"c": given}), reported).field("c").type

    def nest(x: pa.DataType, n: pa.DataType, s: pa.DataType | None = None) -> pa.DataType:
        inner = pa.struct({"x": x, "n": n, "s": s or pa.string()})
        return pa.map_(pa.string(), pa.list_(inner))

    f, d, small, big = pa.float32(), pa.float64(), pa.int16(), pa.int64()
    assert types(None, nest(d, big), nest(f, small)) == nest(f, small)
    assert types(None, nest(f, small), nest(d, big)) == nest(d, big)
    # Nothing but the width of a number is taken from the report.
    dec, wide = pa.decimal128(5, 2), pa.decimal128(9, 2)
    assert types(None, nest(d, big, dec), nest(f, small, wide)) == nest(f, small, dec)
    assert types(None, nest(d, big), nest(d, d)) == nest(d, big)
    # A held column stays where each of its numbers holds the report's or the engine's.
    assert types(nest(f, small), nest(d, big), nest(f, small)) == nest(f, small)
    assert types(nest(d, small), nest(d, big), nest(f, small)) == nest(d, small)
    assert types(nest(f, small), nest(d, big), nest(f, big)) == nest(d, big)
    assert types(nest(f, small, dec), nest(d, big, wide), nest(f, small, dec)) == nest(d, big, wide)


@pytest.mark.parametrize("engine", PROFILED)
def test_a_sink_of_ones_own_gets_the_reports_types(engine):
    on = _on(engine)
    got: list[pa.Table] = []

    class Own(Sink):
        def write(self, change: SinkChange) -> None:
            got.extend([change.table, change.inserts])

    node = StaticSource(_rows(1, 2), name="t").pipe(sv.sql(QUERY, name="t"))
    node.write(sink_from(got.append, name="fn")).refresh(engine=on)
    node.write(Own("own")).refresh(engine=on)
    assert len(got) == 3
    for table in got:
        assert _types(table) == {c: _plain(t) for c, t in TYPES.items()}
        assert table.num_rows == 2


def _stored_twice(kind: str, tmp_path):
    """Two stored nodes, `o` and `second` over it, as a job builds them; and what reads the
    second's table."""
    first, _ = _sink(kind, tmp_path)
    second, read = _sink(kind, tmp_path, "second")

    def job(src: Any, one: str, two: str) -> Any:
        node = src.pipe(sv.sql(one, name="t")).write(first())
        return node.pipe(sv.sql(two, name="o")).write(second())

    return job, read


SMALL = pa.schema({"id": pa.int64(), "a": pa.int16(), "b": pa.int8(), "l": pa.list_(pa.int16())})


def _small(*ids: int) -> pa.Table:
    rows = [{"id": i, "a": i % 3, "b": i % 2, "l": [i, None]} if i % 4 else {"id": i} for i in ids]
    return pa.Table.from_pylist(rows, schema=SMALL)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("kind", ["delta", "iceberg"])
@pytest.mark.parametrize(
    "query, types",
    [
        ("SELECT id, a, b FROM o", [pa.int64(), pa.int16(), pa.int8()]),
        ("SELECT id, COALESCE(a, 0) AS a, b FROM o", [pa.int64(), pa.int64(), pa.int8()]),
        ("SELECT a, b, count(*) AS n FROM o GROUP BY a, b", [pa.int16(), pa.int8(), pa.int64()]),
        ("SELECT id, l FROM o", [pa.int64(), pa.list_(pa.int16())]),
    ],
    ids=["columns", "coalesce", "group", "list"],
)
def test_a_node_reads_a_stored_small_integer_after_a_restart(query, types, kind, engine, tmp_path):
    """#6618: Iceberg holds a SMALLINT and a TINYINT as INTEGER, which the reports of a node
    over the table cover: the second node's new table has the reports' types, and keeps them."""
    on = _on(engine)
    job, read = _stored_twice(kind, tmp_path)
    src = StaticSource(_small(1, 2, 3, 4), name="t")
    # A change replaces an Iceberg table that has a list, and hides how a batch is merged.
    one = f"SELECT id, {'l' if ' l ' in query else 'a, b'} FROM t"
    job(src, one, query).refresh(engine=on)
    want = [_plain(t, kind) for t in types]
    assert list(_types(read()).values()) == want
    for ids in ((5, 6), (7, 8)):
        src.apply(Changes(inserts=_small(*ids)))
        job(src, one, query).refresh(engine=on, audit=True)  # built over the stored tables
        assert list(_types(read()).values()) == want
    fresh = src.pipe(sv.sql(one, name="t")).pipe(sv.sql(query, name="o"))
    fresh.refresh(engine=on)
    key = {"a", "b"} if "GROUP" in query else {"id"}

    def rows(table: pa.Table) -> list[dict[str, Any]]:
        return sorted(table.to_pylist(), key=lambda r: [str(r[k]) for k in sorted(key)])

    assert rows(read()) == rows(fresh.to_arrow().cast(read().schema))


@pytest.mark.parametrize("engine", PROFILED)
def test_a_small_integer_added_later_is_read_after_a_restart(engine, tmp_path):
    on = _on(engine)
    job, read = _stored_twice("iceberg", tmp_path)
    src = StaticSource(_small(1, 2, 3), name="t")
    job(src, "SELECT id FROM t", "SELECT id FROM o").refresh(engine=on)
    later = "SELECT id, a, b FROM t", "SELECT id, a, b FROM o"
    job(src, *later).refresh(engine=on)
    src.apply(Changes(inserts=_small(5)))
    job(src, *later).refresh(engine=on, audit=True)
    assert _types(read()) == {"id": pa.int64(), "a": pa.int32(), "b": pa.int32()}
    assert [r["a"] for r in _sorted(read())] == [1, 2, 0, 2]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_value_beyond_the_stored_type_stops_a_restarted_job(engine, tmp_path, monkeypatch):
    """No report should state INTEGER for such a value. Were one to, the write still checks it."""
    on = _on(engine)
    job, read = _stored_twice("iceberg", tmp_path)
    src = StaticSource(_small(1, 2, 3).select(["id", "a"]), name="t")
    big = pa.table({"id": [2**40 + 1], "a": [1]}, schema=src.schema())
    queries = "SELECT id, a FROM t", "SELECT id, a, id AS c FROM o"
    with monkeypatch.context() as before:
        before.setattr(sinks, "sink_types", _narrow_c)
        job(src, *queries).refresh(engine=on)
        src.apply(Changes(inserts=big))
        node = job(src, *queries)
        with pytest.raises(Exception, match="(?i)not (fit|in range)|out of range|overflow|conver"):
            node.refresh(engine=on)
    assert _types(read())["c"] == pa.int32()
    assert [r["id"] for r in _sorted(read())] == [1, 2, 3]


def _narrow_c(stored: Any, engine: pa.Schema, reported: Any) -> pa.Schema:
    return pa.schema([f.with_type(pa.int32()) if f.name == "c" else f for f in engine])


@pytest.mark.parametrize("least", [None, pa.int32()], ids=["delta", "iceberg"])
def test_integer_covers_a_small_one_only_where_the_format_has_none(least):
    """A SMALLINT column that Delta gives as INTEGER has been widened: the report, of the
    narrow one, says nothing of its values."""
    small = [pa.int8(), pa.int16(), pa.list_(pa.int16()), pa.list_(pa.list_(pa.int8()))]
    small += [pa.struct({"n": pa.int8()}), pa.map_(pa.int16(), pa.list_(pa.int16()))]
    for t in small:
        assert sinks._at_least(t, least) == (t if least is None else _as(t, least))
    for t in (pa.int32(), pa.int64(), pa.list_(pa.int64()), pa.float32(), pa.string()):
        assert sinks._at_least(t, least) == t


def _as(t: pa.DataType, leaf: pa.DataType) -> pa.DataType:
    if pa.types.is_struct(t):
        return pa.struct([f.with_type(_as(f.type, leaf)) for f in t])
    if pa.types.is_map(t):
        return pa.map_(_as(t.key_type, leaf), _as(t.item_type, leaf))
    return pa.list_(_as(t.value_type, leaf)) if pa.types.is_list(t) else leaf


# A node's own readers (#7090, ruling 660 C and D).


def _node(engine: str, query: Any) -> Any:
    """A node `v` of `query` over a source `t`, refreshed."""

    def v(t: Any) -> Any:
        return query(t)

    node = sv.transform()(v)(StaticSource(_rows(1, 2, 3), name="t"))
    node.refresh(engine=_on(engine))
    return node


READ = ["id", "a", "b", "f", "l"]


def _joined(t: Any) -> Any:
    held = _rows(1, 3).select(["id", "a", "b"]).rename_columns(["id", "u", "w"])
    return t.join(ibis.memtable(held), "id").select("id", "u", "w", "f")


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(
    "query, types, n",
    [
        (lambda t: t.select(READ), {c: TYPES[c] for c in READ}, 3),
        (lambda t: t.filter(t.id > 9).select(READ), {c: TYPES[c] for c in READ}, 0),
        (
            _joined,
            {"id": pa.int64(), "u": pa.int16(), "w": pa.int32(), "f": pa.float32()},
            2,
        ),
        (lambda t: t.select("id", c=t.a.coalesce(t.a)), {"id": pa.int64(), "c": pa.int64()}, 3),
    ],
    ids=["columns", "no rows", "memtable", "computed"],
)
def test_a_nodes_readers_give_the_reports_types(query, types, n, engine):
    polars = pytest.importorskip("polars")
    node = _node(engine, query)
    rows = node.to_arrow()
    assert (_types(rows), rows.num_rows) == (types, n)
    assert node.to_polars().schema == polars.from_arrow(rows).schema
    assert node.to_pandas().dtypes.equals(rows.to_pandas().dtypes)
    # `table` states a FLOAT as the engine holds it.
    held = node.table.get_backend()._sverify_connection.schema("v")
    table, read = node.table, node.table.to_pyarrow()
    want = {c: held.field(c).type if c == "f" else t for c, t in types.items()}
    assert {c: _plain(t.to_pyarrow()) for c, t in table.schema().items()} == want
    assert (_types(read), read.num_rows) == (want, n)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(
    "query, key, n",
    [
        (lambda v: v.join(v.view(), "b").select("b"), "b", 2),
        (lambda v: v.filter(v.b > 10).select("id"), None, 1),
        (lambda v: v.select("id", "l"), None, 2),
    ],
    ids=["join on a narrow key", "filter on a narrow column", "a FLOAT not read"],
)
def test_a_query_over_a_nodes_table_stays_proved(query, key, n, engine):
    """A cast in the table hid a key from the proof, and one to FLOAT refused every query."""
    node = _node(engine, lambda t: t.filter(t.id != 2).select(READ))
    keys = [sv.unique(key)] if key else []
    report = sv.verify(query(node.table), requires={"v": keys}, ensures=keys)
    assert report.verdict == "proved", report
    assert report.run(node.table.get_backend()._sverify_connection).num_rows == n


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("contracted", [True, False])
def test_a_contract_builds_on_a_nodes_table(contracted, engine):
    """The stated types were refused as another table's, and the node's contract was lost."""
    unique = [sv.unique("id")] if contracted else []

    @sv.transform(requires={"t": unique}, ensures=unique)
    def v(t):
        return t.select("id", c=t.a.coalesce(t.a), b=t.b)

    @sv.transform(requires={"x": unique}, ensures=unique)
    def over(x):
        return x.select("id", "c", n=x.b)

    node = v(StaticSource(_rows(1, 2, 3), name="t"))
    node.refresh(engine=_on(engine))
    held = vars(node.table.get_backend())["_sverify_connection"].table("v")
    assert node.table.schema() != held.schema()  # else this tests nothing
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = over(node.table)
    assert provenance(node.table) is not None
    assert provenance(out) is not None
    assert out.to_pyarrow().num_rows == 3


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(
    "column, narrow, value",
    [("id", pa.int16(), "1099511627777"), ("g", pa.float32(), "0.1")],
    ids=["int", "float"],
)
def test_a_reader_raises_on_a_value_that_the_reports_type_does_not_hold(
    column, narrow, value, engine, monkeypatch
):
    """No report should state such a type. Were one to, no value is rounded or wrapped."""
    table = pa.table({"id": pa.array([2, 2**40 + 1], pa.int64()), "g": [0.5, 0.1]})
    node = StaticSource(table, name="t").pipe(sv.sql("SELECT id, g FROM t", name="t"))
    node.refresh(engine=_on(engine))

    def wrong(stored, engine, reported):
        return pa.schema([f.with_type(narrow) if f.name == column else f for f in engine])

    monkeypatch.setattr(sinks, "sink_types", wrong)
    was = "double" if column == "g" else "int64"
    with pytest.raises(ValueError, match=f"{column!r} is {narrow} .* as {was} .*{value}"):
        node.to_arrow()
    if column == "id":
        read = sv.verify(node.table.select("id"))
        with pytest.raises(PreconditionError, match="id"):
            read.run(vars(node.table.get_backend())["_sverify_connection"])
