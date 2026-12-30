"""A resumed node goes on only where its new rows can meet the stored ones: another engine
rounds alike (#5220), a column keeps its kind (#5575), and a column that lost its NOT NULL
since the proof gives no wrong row (#5921)."""

import datetime as d
from collections import Counter
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED

pytest.importorskip("deltalake")

from deltalake import DeltaTable, write_deltalake
from ibis import _

from sverify import incremental
from sverify.errors import SinkKept
from sverify.incremental import IncrementalView, ResumeRefused
from sverify.io import DeltaSink, DeltaSource, IcebergSink, Sink

FEED = {"delta.enableChangeDataFeed": "true"}


# --- Another engine (#5220, ruling 654 part 1) --------------------------------

XS = [0.01 + 0.37 * i for i in range(60)]
BOUNDS = [_.x.between(0.001, 40), sv.max_rows(1000)]


def _measured(path: str) -> None:
    rows = {"id": list(range(60)), "g": [i % 4 for i in range(60)], "x": XS}
    write_deltalake(path, pa.table(rows), configuration=FEED)


def _node(tmp_path, query, out: str = "out") -> Any:
    source = DeltaSource(str(tmp_path / "s"), name="t")
    return sv.transform(requires={"t": BOUNDS})(query)(source).write(DeltaSink(str(tmp_path / out)))


def _rows(path) -> list[tuple]:
    return sorted(tuple(r.values()) for r in DeltaTable(str(path)).to_pyarrow_table().to_pylist())


def _moved(tmp_path, query, first: str, second: str) -> str:
    """Stores `query` by one engine, deletes rows and refreshes a restarted job on another;
    how that one started. Its table is what the second engine computes from nothing."""
    _measured(str(tmp_path / "s"))
    _node(tmp_path, query).refresh(engine=first)
    DeltaTable(str(tmp_path / "s")).delete("id % 3 = 0")
    job = _node(tmp_path, query)
    started = str(job.refresh(engine=second).nodes[0].started)
    _node(tmp_path, query, "fresh").refresh(engine=second)
    assert _rows(tmp_path / "out") == _rows(tmp_path / "fresh")
    assert _node(tmp_path, query).refresh(engine=second).nodes[0].started.startswith("resumed")
    return started


def _moves(queries: dict[str, Any], on_spark: str) -> Any:
    """Each query from DuckDB to Polars and back, and one to Spark, where an exact sum's
    pipeline takes a minute."""
    cases = [(n, a, b) for n in queries for a, b in [DUCKDB_POLARS, DUCKDB_POLARS[::-1]]]
    cases.append((on_spark, "polars", "spark"))
    ids = ["-".join(c) for c in cases]
    return pytest.mark.parametrize(
        "query, first, engine", [(queries[n], a, b) for n, a, b in cases], ids=ids
    )


OTHERWISE = {
    "log10": lambda t: t.select("id", y=t.x.log10()),
    "an exact sum beside another double": lambda t: (
        t.group_by("g").aggregate(s=t.x.sum(), n=t.count()).mutate(y=_.s / 3)
    ),
    "a sum of rounded values": lambda t: t.group_by("g").aggregate(s=(t.x / 3).sum()),
}
ALIKE = {
    "x": lambda t: t.select("id", "x"),
    # Polars's quotient is DuckDB's since #6687, so ruling 654's rule no longer applies.
    "x / 3": lambda t: t.select("id", y=t.x / 3),
    "x * 2 + 1": lambda t: t.select("id", y=t.x * 2 + 1),
    "sqrt": lambda t: t.select("id", y=t.x.sqrt()),
    "max": lambda t: t.group_by("g").aggregate(y=t.x.max()),
    "a cast": lambda t: t.select("id", y=t.id.cast("float64")),
    "an exact sum": lambda t: t.group_by("g").aggregate(s=t.x.sum(), n=t.count()),
}


@_moves(OTHERWISE, on_spark="log10")
def test_a_double_that_the_engines_round_is_computed_once(tmp_path, query, first, engine):
    """A resumed node stopped at every refresh: a delete looks for a double that the stored
    row has in other last digits."""
    started = _moved(tmp_path, query, first, engine)
    assert started.startswith("computed: the engine changed ("), started
    assert "may round a double differently" in started


@pytest.mark.parametrize("fmt", ["delta", "iceberg"])
@pytest.mark.parametrize("first, engine", [DUCKDB_POLARS, DUCKDB_POLARS[::-1]])
def test_the_rows_are_replaced_also_over_an_unchanged_source(tmp_path, fmt, first, engine):
    """The sink skipped the write, as its record named the same plan and versions. It kept the
    other engine's doubles, and each restart computed the node again."""
    _measured(str(tmp_path / "s"))
    table = _Table(tmp_path, fmt)

    def job():
        source = DeltaSource(str(tmp_path / "s"), name="t")
        return sv.transform(requires={"t": BOUNDS})(OTHERWISE["log10"])(source).write(table.sink())

    job().refresh(engine=first)
    _node(tmp_path, OTHERWISE["log10"], "fresh").refresh(engine=engine)
    want = [{"id": i, "y": y} for i, y in _rows(tmp_path / "fresh")]
    assert table.held()[1] != want
    node = job()
    done = node.refresh(engine=engine)
    assert str(done.nodes[0].started).startswith("computed: the engine changed")
    (write,) = done.writes
    assert write.mode == "overwrite" and "may round a double differently" in str(write.cause)
    assert table.held()[1] == want
    # Once: neither the running job nor a restarted one writes again.
    for again in (node, job()):
        done = again.refresh(engine=engine)
        assert [w.mode for w in done.writes] == ["skipped"]
    assert str(done.nodes[0].started).startswith("resumed")


def _overtaken(monkeypatch, job, engine: str, other, on: str) -> tuple[Any, Any]:
    """`job` refreshes on `engine`, and `other` commits on the engine `on` just before it."""
    commit, ran = DeltaSink._commit, []

    def late(self, *args, **options):
        if not ran:
            ran.append(None)
            ran[0] = other.refresh(engine=on)
        return commit(self, *args, **options)

    with monkeypatch.context() as patched:
        patched.setattr(DeltaSink, "_commit", late)
        return job.refresh(engine=engine), ran[0]


def _modes(*reports) -> list[str]:
    return [w.mode for r in reports for w in r.writes]


def _goes_on(tmp_path, engine: str) -> None:
    """The table is what `engine` computes, and a restarted job on it applies a delete."""
    for ids in ("id = 0", "id % 2 = 0"):
        _node(tmp_path, OTHERWISE["log10"], f"fresh {ids}").refresh(engine=engine)
        assert _rows(tmp_path / "out") == _rows(tmp_path / f"fresh {ids}")
        DeltaTable(str(tmp_path / "s")).delete(ids)
        done = _node(tmp_path, OTHERWISE["log10"]).refresh(engine=engine)
        assert str(done.nodes[0].started).startswith("resumed")


def test_of_two_jobs_on_the_new_engine_one_replaces_the_rows(tmp_path, monkeypatch):
    """Both computed the node again. The later one finds this engine in the record, and once
    a job on the old engine has replaced the rows, it writes its own whole."""
    _measured(str(tmp_path / "s"))
    query = OTHERWISE["log10"]
    _node(tmp_path, query).refresh(engine="duckdb")
    late = _node(tmp_path, query)
    done, first = _overtaken(monkeypatch, late, "polars", _node(tmp_path, query), "polars")
    for ran in (first, done):
        assert ran.nodes[0].started.startswith("computed: the engine changed")
    assert _modes(first, done) == ["overwrite", "skipped"]
    assert _modes(_node(tmp_path, query).refresh(engine="duckdb")) == ["overwrite"]
    assert _modes(late.refresh(engine="polars")) == ["overwrite"]
    _goes_on(tmp_path, "polars")


def test_a_running_job_does_not_go_on_from_another_engines_rows(tmp_path):
    """A node moves to Polars while its old job still runs: that one merged its next change
    into Polars's rows, under a record that named DuckDB."""
    _measured(str(tmp_path / "s"))
    query = OTHERWISE["log10"]
    old = _node(tmp_path, query)
    old.refresh(engine="duckdb")
    assert _modes(_node(tmp_path, query).refresh(engine="polars")) == ["overwrite"]
    assert _modes(old.refresh(engine="duckdb")) == ["skipped"]
    more = {"id": [99], "g": [1], "x": [3.3]}
    write_deltalake(str(tmp_path / "s"), pa.table(more), mode="append")
    assert _modes(old.refresh(engine="duckdb")) == ["overwrite"]
    _goes_on(tmp_path, "duckdb")


class _Unread(Sink):
    """It keeps retired rows and can't be read back; `held` has its rows and record."""

    keeps_retired = True

    def __init__(self, held):
        super().__init__("unread")
        self.held = held

    def contract(self, version=None):
        return self.held["record"]

    def write(self, change):
        def rows(table):
            return Counter(tuple(r.values()) for r in table.to_pylist())

        kept = Counter() if change.replace else self.held["rows"] - rows(change.deletes)
        self.held.update(rows=kept + rows(change.inserts), record=change.contract)


def test_jobs_on_two_engines_over_a_sink_that_cant_be_read_back(tmp_path):
    """The second one took the first's rows for its own, and its delete found no row."""
    _measured(str(tmp_path / "s"))
    held: dict[str, Any] = {"rows": Counter(), "record": None}

    def job():
        source = DeltaSource(str(tmp_path / "s"), name="t")
        node = sv.transform(requires={"t": BOUNDS})(OTHERWISE["log10"])(source)
        return node.write(_Unread(held))

    jobs = {engine: job() for engine in DUCKDB_POLARS}
    for engine, node in jobs.items():
        node.refresh(engine=engine)
    for i, engine in enumerate([*reversed(DUCKDB_POLARS), *DUCKDB_POLARS]):
        DeltaTable(str(tmp_path / "s")).delete(f"id = {i}")
        jobs[engine].refresh(engine=engine)
        _node(tmp_path, OTHERWISE["log10"], f"fresh{i}").refresh(engine=engine)
        assert sorted(held["rows"].elements()) == _rows(tmp_path / f"fresh{i}")


@_moves(ALIKE, on_spark="x")
def test_rows_that_are_the_same_on_both_engines_resume(tmp_path, query, first, engine):
    started = _moved(tmp_path, query, first, engine)
    assert started.startswith("resumed from") and f"{first} → {engine}" in started


DECIDES = {
    "a filter": lambda t: t.filter(t.x.log10() > 0.5).select("id"),
    "a CASE": lambda t: t.select("id", y=(t.x.log10() > 0.5).ifelse(1, 2)),
}


@pytest.mark.parametrize("query", DECIDES.values(), ids=DECIDES)
def test_a_decision_on_a_rounded_double_moves_to_no_other_engine(tmp_path, query):
    """Polars could keep other rows than DuckDB did, and a delete would find none to take
    back. The run refuses such a node there before it looks at what is stored."""
    _measured(str(tmp_path / "s"))
    _node(tmp_path, query).refresh(engine="duckdb")
    held = _rows(tmp_path / "out")
    with pytest.raises(sv.errors.RouteError):
        _node(tmp_path, query).refresh(engine="polars")
    assert _rows(tmp_path / "out") == held


def test_another_version_of_the_engine_resumes(tmp_path, monkeypatch):
    """Ruling 654, E4: one engine is taken to give the same doubles in each supported version."""
    _measured(str(tmp_path / "s"))
    query = OTHERWISE["log10"]
    _node(tmp_path, query).refresh(engine="duckdb")
    now = incremental._plugins.runtime("duckdb")
    monkeypatch.setattr(
        incremental._plugins, "runtime", lambda e: {**now, "engine_version": "9.9.9"}
    )
    started = str(_node(tmp_path, query).refresh(engine="duckdb").nodes[0].started)
    assert started.startswith("resumed from") and "9.9.9" in started


@pytest.mark.parametrize("rounded", [True, False], ids=["log10", "a quotient"])
def test_a_source_that_forgot_rows_stops_the_node(tmp_path, rounded):
    """Computed again, the node would lose the final buckets that only its sink holds. A quotient
    is the same on both engines (#6687), so ruling 654 lets its node go on."""
    path, out = str(tmp_path / "s"), str(tmp_path / "out")
    start = d.datetime(2026, 1, 1)

    def put(hours):
        rows = {"ts": [start + d.timedelta(hours=h) for h in hours], "x": [0.3 + h for h in hours]}
        write_deltalake(path, pa.table(rows), mode="append", configuration=FEED)

    @sv.transform(requires={"t": [sv.arrives_within("ts", "PT1H"), _.x.between(0.1, 40)]})
    def hourly(t):
        counted = t.group_by(t.ts.truncate("h").name("h")).aggregate(n=t.count())
        return counted.mutate(y=(_.n * 1.0 + 1.0).log10() if rounded else _.n / 3)

    def job():
        return hourly(DeltaSource(path, name="t")).write(DeltaSink(out))

    put(range(6))
    job().refresh(engine="duckdb")
    put([8])
    job().refresh(engine="duckdb")
    DeltaTable(path).delete("ts < '2026-01-01T02:00:00'")
    job().refresh(engine="duckdb")
    held = _rows(out)
    if rounded:
        with pytest.raises(SinkKept):
            job().refresh(engine="polars")
    else:
        (done,) = job().refresh(engine="polars").nodes
        assert str(done.started).startswith("resumed")
    assert _rows(out) == held


def test_rows_that_a_rerun_may_change_are_never_stored(tmp_path):
    """`ViewContract.deterministic` speaks for the portable semantics; under an engine's own,
    where a double sum's order decides a row, the rerun check stops the node (ruling 654, E6)."""
    _measured(str(tmp_path / "s"))

    def least(t):
        first = t.group_by("g").aggregate(s=t.x.sum()).order_by(["s", "g"]).limit(1)
        return t.semi_join(first, "g").aggregate(m=t.id.sum())

    source = DeltaSource(str(tmp_path / "s"), name="t")
    node = sv.transform(requires={"t": BOUNDS}, semantics="duckdb")(least)(source)
    assert node.report.deterministic and node.report._rows_exact["duckdb"] is False
    with pytest.raises(sv.errors.RouteError):
        node.write(DeltaSink(str(tmp_path / "out"))).refresh(engine="duckdb")
    assert not DeltaTable.is_deltatable(str(tmp_path / "out"))


# --- A column of another kind (#5575, ruling 654 part 3) ------------------------

KINDS: dict[str, list[Any]] = {
    "int64": [1, 7],
    "float64": [0.5, 2.5],
    "decimal128(9, 2)": [Decimal("1.25"), Decimal("7.50")],
    "bool": [True, False],
    "string": ["001", "007"],
    "date32": [d.date(2026, 1, 1), d.date(2026, 1, 2)],
    "timestamp": [d.datetime(2026, 1, 1, 5), d.datetime(2026, 1, 2, 5)],
    "timestamptz": [d.datetime(2026, 1, 1, 5, tzinfo=d.UTC), d.datetime(2026, 1, 2, tzinfo=d.UTC)],
}
TYPES = {
    "int64": pa.int64(),
    "float64": pa.float64(),
    "decimal128(9, 2)": pa.decimal128(9, 2),
    "bool": pa.bool_(),
    "string": pa.string(),
    "date32": pa.date32(),
    "timestamp": pa.timestamp("us"),
    "timestamptz": pa.timestamp("us", "UTC"),
}
PAIRS = [(a, b) for a in KINDS for b in KINDS if a != b]


@pytest.fixture
def alike(monkeypatch):
    """Two nodes with one digest, as when a release changes a column and misses its entry."""
    monkeypatch.setattr(IncrementalView, "digest", property(lambda self: "same"))
    monkeypatch.setattr(IncrementalView, "_unseen", lambda self, record: ())


class _Table:
    """A sink and what its table holds."""

    def __init__(self, tmp_path, kind: str):
        self.path, self.kind = str(tmp_path / "o"), kind
        if kind == "iceberg":
            catalogs = pytest.importorskip("pyiceberg.catalog.sql")
            where = f"sqlite:///{tmp_path}/c.db"
            self.catalog = catalogs.SqlCatalog("c", uri=where, warehouse=f"file://{tmp_path}")
            self.catalog.create_namespace("db")

    def sink(self):
        return DeltaSink(self.path) if self.kind == "delta" else IcebergSink(self.catalog, "db.o")

    def held(self) -> tuple[Any, list]:
        if self.kind == "delta":
            rows = DeltaTable(self.path).to_pyarrow_table()
        else:
            rows = self.catalog.load_table("db.o").scan().to_arrow()
        return rows.schema.field("y").type, sorted(rows.to_pylist(), key=lambda r: r["id"])


def _source(tmp_path, columns: dict[str, pa.Array]) -> str:
    path = str(tmp_path / "s")
    n = len(next(iter(columns.values())))
    write_deltalake(path, pa.table({"id": list(range(n)), **columns}), configuration=FEED)
    return path


def _picks(path: str, column: str, table: _Table) -> Any:
    node = sv.transform()(lambda t: t.select("id", y=t[column]))
    return node(DeltaSource(path, name="t")).write(table.sink())


def _more(path: str, columns: dict[str, pa.Array], row: int = 100) -> None:
    write_deltalake(path, pa.table({"id": [row], **columns}), mode="append")


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("fmt", ["delta", "iceberg"])
@pytest.mark.parametrize("old, new", [("int64", "string"), ("int64", "float64")])
def test_a_column_of_another_kind_stops_before_the_write(tmp_path, alike, fmt, old, new, engine):
    """The merge stored `'007'` as 7 and, on Polars, 2.5 as 2."""
    columns = {"a": pa.array(KINDS[old], TYPES[old]), "b": pa.array(KINDS[new], TYPES[new])}
    path, table = _source(tmp_path, columns), _Table(tmp_path, fmt)
    _picks(path, "a", table).refresh(engine=engine)
    held = table.held()
    _more(path, {c: a[:1] for c, a in columns.items()})
    with pytest.raises(ResumeRefused, match=r"'y' as int64, and the node gives .*new sink"):
        _picks(path, "b", table).refresh(engine=engine)
    assert table.held() == held


@pytest.mark.parametrize("old, new", PAIRS)
def test_no_two_kinds_are_merged(tmp_path, alike, old, new):
    columns = {"a": pa.array(KINDS[old], TYPES[old]), "b": pa.array(KINDS[new], TYPES[new])}
    path, table = _source(tmp_path, columns), _Table(tmp_path, "delta")
    _picks(path, "a", table).refresh(engine="duckdb")
    held = table.held()
    _more(path, {c: a[:1] for c, a in columns.items()})
    with pytest.raises(ResumeRefused, match="column 'y'"):
        _picks(path, "b", table).refresh(engine="duckdb")
    assert table.held() == held


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("fmt", ["delta", "iceberg"])
def test_a_deleted_row_of_another_kind_stops_too(tmp_path, alike, fmt, engine):
    """The delete would look for `'7'` among integers: it never takes another row."""
    columns = {"a": pa.array([1, 7]), "b": pa.array(["1", "7"])}
    path, table = _source(tmp_path, columns), _Table(tmp_path, fmt)
    _picks(path, "a", table).refresh(engine=engine)
    held = table.held()
    DeltaTable(path).delete("id = 1")
    with pytest.raises(ResumeRefused, match="column 'y'"):
        _picks(path, "b", table).refresh(engine=engine)
    assert table.held() == held


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("fmt", ["delta", "iceberg"])
@pytest.mark.parametrize("new", ["string", "date32", "timestamp"])
def test_a_column_of_nulls_goes_on_until_a_value_comes(tmp_path, alike, fmt, new, engine):
    """Typed NULLs were stored as integers by 0.12.0 (#5452)."""
    nulls = {"a": pa.nulls(2, pa.int64()), "b": pa.nulls(2, TYPES[new])}
    path, table = _source(tmp_path, nulls), _Table(tmp_path, fmt)
    _picks(path, "a", table).refresh(engine=engine)
    job = _picks(path, "b", table)
    _more(path, {c: a[:1] for c, a in nulls.items()})
    job.refresh(engine=engine)
    stored, rows = table.held()
    assert stored == pa.int64() and [r["y"] for r in rows] == [None] * 3
    _more(path, {"a": pa.nulls(1, pa.int64()), "b": pa.array(KINDS[new][:1], TYPES[new])})
    with pytest.raises(ResumeRefused, match="'y' as int64"):
        job.refresh(engine=engine)
    assert table.held() == (stored, rows)


@pytest.mark.parametrize(
    "old, new, values",
    [
        (pa.int64(), pa.int32(), [1, 7]),
        (pa.string(), pa.large_string(), ["a", "b"]),
        (pa.string(), pa.dictionary(pa.int32(), pa.string()), ["a", "b"]),
        (pa.decimal128(12, 2), pa.decimal128(9, 2), [Decimal("1.25"), None]),
    ],
    ids=str,
)
def test_another_width_or_encoding_goes_on(tmp_path, alike, old, new, values):
    columns = {"a": pa.array(values, old), "b": pa.array(values, new)}
    path, table = _source(tmp_path, columns), _Table(tmp_path, "delta")
    _picks(path, "a", table).refresh(engine="duckdb")
    _more(path, {c: a[:1] for c, a in columns.items()})
    _picks(path, "b", table).refresh(engine="duckdb")
    stored, rows = table.held()
    assert stored == old and [r["y"] for r in rows] == [*values, values[0]]


DOUBLES, FLOATS = pa.list_(pa.float64()), pa.list_(pa.float32())
ROW = pa.struct([("p", pa.decimal128(9, 4)), ("q", pa.float64())])
NARROW = pa.struct([("p", pa.decimal128(9, 2)), ("q", pa.float32())])
FIT: dict[str, tuple[pa.DataType, pa.DataType, Any, Any]] = {
    # The table's type, the node's now, a value that fits and one that doesn't.
    "scale": (pa.decimal128(9, 2), pa.decimal128(9, 4), Decimal("1.2300"), Decimal("1.2345")),
    "float": (pa.float32(), pa.float64(), 0.5, 0.1),
    "list of scale": (
        *(pa.list_(pa.decimal128(9, 2)), pa.list_(pa.decimal128(9, 4))),
        *([Decimal("1.2300"), None], [Decimal("1.2345")]),
    ),
    "list of floats": (FLOATS, DOUBLES, [0.5, None, float("nan")], [0.5, 0.1]),
    "struct": (NARROW, ROW, {"p": Decimal("1.2300"), "q": 0.5}, {"p": Decimal("1.2345"), "q": 0.1}),
    "map": (
        pa.map_(pa.string(), FLOATS),
        pa.map_(pa.string(), DOUBLES),
        [("k", [0.5])],
        [("k", [0.1])],
    ),
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("fmt", ["delta", "iceberg"])
@pytest.mark.parametrize("kind", FIT)
def test_a_value_survives_the_stored_type_or_the_write_stops(tmp_path, alike, fmt, kind, engine):
    """A Delta table stored 1.2345 as 1.23 and 0.1 as 0.10000000149011612, and DuckDB gave
    an Iceberg one a file that nobody could read (#6581). Polars and Spark store a list of
    floats as doubles, which hold each value."""
    if kind in {"duckdb": ("struct", "map"), "spark": ("struct", "map")}.get(engine, ()):
        pytest.skip("the engine keeps no such column")
    old, new, fits, lost = FIT[kind]
    columns = {"a": pa.array([None, None], old), "b": pa.array([None, None], new)}
    path, table = _source(tmp_path, columns), _Table(tmp_path, fmt)
    _picks(path, "a", table).refresh(engine=engine)
    job = _picks(path, "b", table)
    want: list[Any] = [None, None]
    for row, value in enumerate((fits, lost), 100):
        _more(path, {"a": pa.nulls(1, old), "b": pa.array([value], new)}, row)
        held = str(table.held())  # as text, where a NaN equals itself
        try:
            job.refresh(engine=engine)
        except ResumeRefused as e:
            assert value is lost, e
            assert str(table.held()) == held
            return
        want.append(value)
        got = pa.array([r["y"] for r in table.held()[1]], new)
        assert str(got) == str(pa.array(want, new))
    assert engine != "duckdb" and kind in ("list of floats", "map"), "stored a narrower type"


def test_leaves_are_compared_without_what_lies_under_a_null() -> None:
    from sverify.incremental import fitted

    def fit(rows: pa.Array, to: pa.DataType) -> pa.Table:
        return fitted(pa.table({"y": rows}), pa.schema([("y", to)]))

    hidden = pa.array([True, False])
    fit(pa.ListArray.from_arrays([0, 1, 2], pa.array([0.1, 0.5]), mask=hidden), FLOATS)
    for kind in ("list of floats", "struct", "map"):
        old, new, fits, lost = FIT[kind]
        fit(pa.array([lost, None, fits, fits], new).slice(1), old)
        with pytest.raises(ValueError, match="fit|data loss"):
            fit(pa.array([fits, None, lost], new).slice(1), old)


# --- NOT NULL that a column loses between the proof and the first refresh (#5921) ----

LEANS = {
    "a filter that NOT NULL makes true": lambda t: t.filter(t.id == t.id).select("v"),
    "NOT IN": lambda t: t.filter(~t.v.isin([6]) | (t.id > 0)).select("v"),
    "FILL NULL": lambda t: t.select(k=t.id.fill_null(-1)),
    "IS NULL": lambda t: t.select("v", k=t.id.isnull()),
    "two counts": lambda t: t.group_by("v").aggregate(n=t.id.count(), m=t.count()),
    "DISTINCT": lambda t: t.select("id").distinct(),
    "an anti join": lambda t: t.anti_join(t.view(), [("id", "v")]).select("v"),
    "MAX": lambda t: t.aggregate(m=t.id.max(), n=t.id.isnull().sum()),
}


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("query", LEANS.values(), ids=LEANS)
def test_a_column_that_lost_its_not_null_gives_no_wrong_row(tmp_path, query, engine):
    """The node is proved over `id NOT NULL`, and its first refresh finds a NULL there: its
    rows are those of a node built since, or the sink refuses them and holds none."""
    path, out, fresh = (str(tmp_path / n) for n in ("s", "out", "fresh"))
    given = pa.schema([pa.field("id", pa.int64(), nullable=False), pa.field("v", pa.int64())])
    write_deltalake(path, pa.table({"id": [1, 5], "v": [5, 6]}, given))

    def node(to: str) -> Any:
        return sv.transform()(query)(DeltaSource(path, name="t")).write(DeltaSink(to))

    job = node(out)
    assert job.report is not None
    now = pa.table({"id": pa.array([1, None], pa.int64()), "v": [5, 6]})
    write_deltalake(path, now, mode="overwrite", schema_mode="overwrite")
    node(fresh).refresh(engine=engine)
    try:
        job.refresh(engine=engine)
    except (sv.errors.PostconditionError, pytest.importorskip("polars").exceptions.SchemaError):
        assert not DeltaTable.is_deltatable(out) or not _rows_of(out)
    else:
        assert sorted(map(repr, _rows_of(out))) == sorted(map(repr, _rows_of(fresh)))


def _rows_of(path: str) -> list[dict]:
    return DeltaTable(path).to_pyarrow_table().to_pylist()
