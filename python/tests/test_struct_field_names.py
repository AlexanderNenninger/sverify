"""A struct column keeps the field names the plan declares on every engine
(#2646): Polars named them `f0`, `f1`, … Nested structs and structs inside
lists keep theirs too. A struct whose names only the query has is refused (#6896)."""

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.errors import RouteError, UnsupportedError
from sverify.io import DeltaSink, DeltaSource, StaticSource
from sverify.plan_json import struct_names

S = pa.struct([("x", pa.int64()), ("y", pa.struct([("z", pa.string())]))])
L = pa.list_(pa.struct([("w", pa.int64()), ("v", pa.struct([("u", pa.string())]))]))
#: NULLs `relabel` keeps NULL: row 2's struct, row 3's nested struct and its
#: field, row 2's list element and the fields of the next one, row 3's list.
ROWS: list[dict[str, Any]] = [
    {"a": 1, "s": {"x": 1, "y": {"z": "p"}}, "l": [{"w": 1, "v": {"u": "p"}}]},
    {"a": 2, "s": None, "l": [None, {"w": None, "v": None}]},
    {"a": 3, "s": {"x": None, "y": None}, "l": None},
]
T = pa.Table.from_pylist(ROWS, pa.schema([("a", pa.int64()), ("s", S), ("l", L)]))
#: A struct the plan builds: Polars names its fields by position, nested ones too,
#: so meeting a table's struct goes through `relabel`'s nested path.
BUILT: dict[str, Any] = {"x": 9, "y": {"z": "k"}}
BUILT_LIST: list[dict[str, Any]] = [{"w": 5, "v": {"u": "k"}}]


def names(t: pa.DataType) -> object:
    """The field names of `t`'s structs, nested ones and those in lists too."""
    if pa.types.is_struct(t):
        return [(f.name, names(f.type)) for f in t]
    if pa.types.is_list(t) or pa.types.is_large_list(t):
        return [names(t.value_type)]
    return None


def _with(row: dict, **kw: object) -> dict:
    return {"a": row["a"], "s": row["s"], **kw}


def _queries(t: ibis.Table) -> dict[str, tuple[ibis.Table, list[dict]]]:
    """Each query and its exact rows."""
    built = ibis.literal(BUILT, type="struct<x: int64, y: struct<z: string>>")
    # A typed NULL the plan builds: `relabel` rebuilds it, and its guard keeps it NULL.
    null = ibis.null().cast("struct<x: int64, y: struct<z: string>>")
    built_list = ibis.literal(BUILT_LIST, type="array<struct<w: int64, v: struct<u: string>>>")
    u = t.select("a", "s", "l")
    late = t.a > 1
    return {
        "select": (u, ROWS),
        "filter": (t.filter(late), ROWS[1:]),
        "union": (u.union(u), ROWS + ROWS),
        "case": (t.select("a", s=ibis.ifelse(late, t.s, t.s)), [_with(r) for r in ROWS]),
        "case-built-else": (
            t.select("a", s=ibis.ifelse(late, t.s, built)),
            [_with(r, s=r["s"] if r["a"] > 1 else BUILT) for r in ROWS],
        ),
        "case-built-then": (
            t.select("a", s=ibis.ifelse(late, built, t.s)),
            [_with(r, s=BUILT if r["a"] > 1 else r["s"]) for r in ROWS],
        ),
        "union-built": (
            t.select("a", "s").union(t.select("a", s=built)),
            [_with(r) for r in ROWS] + [_with(r, s=BUILT) for r in ROWS],
        ),
        "case-null": (
            t.select("a", s=ibis.ifelse(late, t.s, null)),
            [_with(r, s=r["s"] if r["a"] > 1 else None) for r in ROWS],
        ),
        "union-null": (
            t.select("a", "s").union(t.select("a", s=null)),
            [_with(r) for r in ROWS] + [_with(r, s=None) for r in ROWS],
        ),
        "case-built-list": (
            t.select("a", l=ibis.ifelse(late, t.l, built_list)),
            [{"a": r["a"], "l": r["l"] if r["a"] > 1 else BUILT_LIST} for r in ROWS],
        ),
        "union-built-list": (
            t.select("a", "l").union(t.select("a", l=built_list)),
            [{"a": r["a"], "l": r["l"]} for r in ROWS]
            + [{"a": r["a"], "l": BUILT_LIST} for r in ROWS],
        ),
        "field": (
            t.select("a", x=t.s.x, z=t.s.y.z),
            [
                {"a": 1, "x": 1, "z": "p"},
                {"a": 2, "x": None, "z": None},
                {"a": 3, "x": None, "z": None},
            ],
        ),
    }


QUERIES = list(_queries(ibis.table(T.schema, name="t")))


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("query", QUERIES)
def test_struct_fields_keep_the_plans_names(engine: str, query: str) -> None:
    con = sv.connect()
    con.put("t", T)
    e, rows = _queries(con.table("t"))[query]
    report = sv.verify(e)
    assert report.verdict == sv.Verdict.PROVED
    try:
        out = report.run(con, engine)
    except RouteError as err:
        # The SQL writer (DuckDB, Spark) has no form for a struct column, nor for a
        # struct literal, so the route refuses (#5607). Polars has no SQL step: any
        # refusal there fails.
        sql_gap = "#94" in str(err) or 'unsupported literal: {"struct"' in str(err)
        if engine == "polars" or not sql_gap:
            raise
        pytest.skip(f"{engine} writes no struct columns yet (#94)")
    for name in {"s", "l"} & set(out.schema.names):
        assert names(out.schema.field(name).type) == names(T.schema.field(name).type)
    got = sorted(out.to_pylist(), key=repr)
    assert len(got) == len(rows)
    for have, want in zip(got, sorted(rows, key=repr), strict=True):
        assert have == want


IDS = pa.schema([("a", pa.int64())])
BUILT_TYPE = "struct<x: int64, y: struct<z: string>>"


def _ids(*ids: int) -> pa.Table:
    return pa.table({"a": pa.array(ids, pa.int64())}, schema=IDS)


#: Queries whose result has a struct that no table has: nothing but the query has its names.
ONLY_BUILT = {
    "struct": lambda t: ibis.literal(BUILT, type=BUILT_TYPE),
    "list": lambda t: ibis.literal([BUILT, None], type=f"array<{BUILT_TYPE}>"),
    "null": lambda t: ibis.null().cast(BUILT_TYPE),
    "case": lambda t: ibis.ifelse(
        t.a > 1, ibis.literal(BUILT, type=BUILT_TYPE), ibis.null().cast(BUILT_TYPE)
    ),
    "case list": lambda t: ibis.ifelse(
        t.a > 1,
        ibis.literal([BUILT], type=f"array<{BUILT_TYPE}>"),
        ibis.null().cast(f"array<{BUILT_TYPE}>"),
    ),
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("query", ONLY_BUILT)
def test_a_struct_only_the_query_has_is_refused(engine: str, query: str) -> None:
    """Its fields came back as `f0` and `f1` on Polars (#6896)."""
    con = sv.connect()
    con.put("t", _ids(1, 2))
    t = ibis.table({"a": "int64"}, name="t")
    report = sv.verify(t.select("a", s=ONLY_BUILT[query](t)))
    says = r"loses its field names on Polars \(s\)" if engine == "polars" else "refused on"
    with pytest.raises(RouteError, match=says) as refused:
        report.run(con, engine)
    if engine == "polars":
        assert "run it with" not in str(refused.value)  # no other engine runs it


@pytest.fixture(params=["state", "delta", "iceberg"])
def stored(request: pytest.FixtureRequest, tmp_path: Path) -> tuple[Any, Any]:
    """A function that writes a node to the sink, and one that reads the stored rows, None
    without a table. Without a sink, the rows are the node's own."""
    pytest.importorskip("sverify_polars")
    if request.param == "state":
        nodes: list[Any] = []

        def keep(node: Any) -> Any:
            nodes.append(node)
            return node

        return keep, lambda: nodes[0].to_arrow() if nodes[0]._stage else None
    if request.param == "delta":
        deltalake = pytest.importorskip("deltalake")
        path = str(tmp_path / "out")

        def rows() -> pa.Table | None:
            if not deltalake.DeltaTable.is_deltatable(path):
                return None
            return deltalake.DeltaTable(path).to_pyarrow_table()

        return lambda node: node.write(DeltaSink(path)), rows
    sql = pytest.importorskip("pyiceberg.catalog.sql")
    from sverify.io import IcebergSink

    db = f"sqlite:///{tmp_path}/catalog.db"
    catalog = sql.SqlCatalog("test", uri=db, warehouse=f"file://{tmp_path}/warehouse")
    catalog.create_namespace("db")
    return (
        lambda node: node.write(IcebergSink(catalog, "db.out")),
        lambda: (
            catalog.load_table("db.out").scan().to_arrow()
            if catalog.table_exists("db.out")
            else None
        ),
    )


def _tagged(query: str, *ids: int) -> tuple[Any, StaticSource]:
    @sv.transform()
    def tagged(t):
        return t.select("a", s=ONLY_BUILT[query](t))

    source = StaticSource(_ids(*ids), name="t")
    return tagged(source), source


FIRST = pytest.mark.parametrize("first", [(), (1,), (2,)], ids=["no rows", "only NULLs", "a value"])


@FIRST
@pytest.mark.parametrize("query", ONLY_BUILT)
def test_a_pipeline_refuses_a_struct_only_the_query_has(
    query: str, first: tuple, stored: tuple[Any, Any]
) -> None:
    """After a first refresh with no value the view had the names `x` and `y`, and later
    rows, named `f0` and `f1`, were stored with every field NULL (#6896)."""
    write, read = stored
    node = write(_tagged(query, *first)[0])
    with pytest.raises(RouteError, match="loses its field names on Polars"):
        node.refresh(engine="polars")
    assert read() is None


@FIRST
@pytest.mark.parametrize("more", [(), (4,)], ids=["no new rows", "a new row"])
@pytest.mark.parametrize(
    "stored, query",
    # Delta stores no struct that is NOT NULL, and pyiceberg no NULL list of structs.
    [("delta", "case"), ("delta", "case list"), ("iceberg", "case"), ("iceberg", "list")],
    indirect=["stored"],
)
def test_a_table_of_an_older_sverify_gets_no_more_rows(
    query: str,
    first: tuple,
    more: tuple,
    stored: tuple[Any, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Such a table holds `f0` and `f1`, or NULL fields. After the upgrade, a restart, the same
    query stops before it writes, and the table stays as it is."""
    from sverify import engine as runs
    from sverify_polars import engine, expr

    write, read = stored
    with monkeypatch.context() as old:
        old.setattr(expr, "positional_name", lambda i: f"f{i}")
        old.setattr(engine, "unnamed", lambda t: False)
        old.setattr(runs, "_REFUSALS", {})  # a restart forgets what the old version answered
        node, source = _tagged(query, *first)
        node = write(node)
        node.refresh(engine="polars")
        source.replace(_ids(*first, 3), 1)
        node.refresh(engine="polars")
    before = read()
    assert len(before) == len(first) + 1
    (value,) = [r["s"] for r in before.to_pylist() if r["a"] == 3]
    fields = value[0] if isinstance(value, list) else value
    assert set(fields) == {"f0", "f1"} or fields == {"x": None, "y": None}
    again = write(_tagged(query, *first, 3, *more)[0])
    with pytest.raises(RouteError, match="loses its field names on Polars"):
        again.refresh(engine="polars")
    assert read().equals(before)


#: The same over a table with a struct column, whose names the result doesn't get.
BESIDE_A_TABLES = {
    "distinct": lambda t: t.select(v=ibis.literal(BUILT, type=BUILT_TYPE)).distinct(),
    "nullif": lambda t: t.select("a", v=ibis.literal(BUILT, type=BUILT_TYPE).nullif(t.s)),
}


@pytest.mark.parametrize("query", BESIDE_A_TABLES)
def test_a_built_struct_beside_a_tables_is_refused(query: str, stored: tuple[Any, Any]) -> None:
    """The route isn't asked about a table with a struct column, so the run refuses."""
    con = sv.connect(engine="polars")
    con.put("t", T)
    refused = pytest.raises(
        (RouteError, UnsupportedError), match=r"loses its field names on Polars \(v\)"
    )
    with refused:
        sv.verify(BESIDE_A_TABLES[query](con.table("t"))).run(con, "polars")

    @sv.transform()
    def built(t):
        return BESIDE_A_TABLES[query](t)

    write, read = stored
    node = write(built(StaticSource(T.slice(0, 0), name="t")))
    with refused:
        node.refresh(engine="polars")
    assert read() is None


def test_a_pipeline_stores_a_built_struct_under_a_tables_names() -> None:
    pytest.importorskip("sverify_polars")

    @sv.transform()
    def filled(t):
        return t.select("a", s=t.s.fill_null(ibis.literal(BUILT, type=BUILT_TYPE)))

    source = StaticSource(T.select(["a", "s"]).slice(0, 0), name="t")
    node = filled(source)
    node.refresh(engine="polars")
    source.replace(T.select(["a", "s"]), 1)
    node.refresh(engine="polars")
    got = sorted(node.to_arrow().select(["a", "s"]).to_pylist(), key=lambda r: r["a"])
    assert got == [_with(r, s=r["s"] or BUILT) for r in ROWS]


def test_polars_runs_a_query_that_only_reads_a_built_struct() -> None:
    """The result has no struct, or one of a table whose fields are called `f0` and `f1`."""
    pytest.importorskip("sverify_polars")
    con = sv.connect(engine="polars")
    fields = pa.struct([("f0", pa.int64()), ("f1", pa.string())])
    rows = [{"a": 1, "s": {"f0": 1, "f1": "x"}}, {"a": 2, "s": {"f0": 2, "f1": None}}]
    con.put("t", pa.Table.from_pylist(rows, pa.schema([("a", pa.int64()), ("s", fields)])))
    t = con.table("t")
    built = ibis.literal({"f0": 1, "f1": "x"}, type="struct<f0: int64, f1: string>")
    assert sv.verify(t.filter(t.s == built)).run(con, "polars").to_pylist() == rows[:1]
    assert sv.verify(t.filter(t.s == built).select("a")).run(con, "polars").to_pylist() == [
        {"a": 1}
    ]


#: A table whose structs hold each kind of literal, NULL at every level, and a decimal with fewer
#: digits than its column.
KINDS = pa.struct(
    [
        ("d", pa.decimal128(12, 2)),
        ("at", pa.timestamp("us")),
        ("on", pa.date32()),
        ("f", pa.float64()),
        ("b", pa.bool_()),
        ("l", pa.list_(pa.struct([("w", pa.int64())]))),
    ]
)
KIND_ROWS: list[dict[str, Any]] = [
    {
        "k": {
            "d": Decimal("1.50"),
            "at": datetime(2020, 2, 29, 1, 2, 3, 4),
            "on": date(1900, 1, 1),
            "f": float("inf"),
            "b": True,
            "l": [{"w": 1}, None, {"w": None}],
        }
    },
    {"k": None},
    {"k": {"d": None, "at": None, "on": None, "f": None, "b": None, "l": None}},
    {"k": {"d": Decimal("-1234567890.25"), "at": None, "on": None, "f": -0.5, "b": False, "l": []}},
]


@pytest.mark.parametrize(
    "table",
    [T, T.slice(0, 0), T.slice(1, 1), pa.Table.from_pylist(KIND_ROWS, pa.schema([("k", KINDS)]))],
    ids=["rows", "no rows", "a NULL", "each type"],
)
def test_a_memtables_struct_keeps_its_names(table: pa.Table) -> None:
    """The plan names them, though a literal doesn't (#7039). The names came back as `f0` and
    `f1`, and were then refused."""
    pytest.importorskip("sverify_polars")
    con = sv.connect(engine="polars")
    out = sv.verify(ibis.memtable(table)).run(con, "polars")
    for name in table.column_names:
        assert names(out.schema.field(name).type) == names(table.schema.field(name).type)
    assert sorted(out.to_pylist(), key=repr) == sorted(table.to_pylist(), key=repr)


def test_a_memtables_struct_meets_a_tables() -> None:
    pytest.importorskip("sverify_polars")
    con = sv.connect(engine="polars")
    con.put("t", T)
    both = ibis.memtable(T).union(con.table("t"))
    joined = con.table("t").select("a").join(ibis.memtable(T), "a")
    for query, rows in ((both, ROWS + ROWS), (joined, ROWS)):
        out = sv.verify(query).run(con, "polars")
        assert names(out.schema.field("s").type) == names(S)
        assert sorted(out.to_pylist(), key=repr) == sorted(rows, key=repr)


@pytest.mark.parametrize("old", ["names", "nulls"])
@pytest.mark.parametrize("stored", ["delta", "iceberg"], indirect=True)
def test_a_memtables_struct_in_a_table_of_an_older_sverify(
    old: str, stored: tuple[Any, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Such a table holds `f0` and `f1`, or NULL in place of each value. After the upgrade, a
    restart stops at the first without a write, and gives the second its values (#7039)."""
    deltalake = pytest.importorskip("deltalake")
    import polars as pl

    from sverify.incremental import ResumeRefused
    from sverify_polars import engine, expr

    write, read = stored
    rows = [{"a": i, "s": {"x": i, "y": {"z": "p"}}} for i in (1, 2, 3)]
    memtable = ibis.memtable(pa.Table.from_pylist(rows, pa.schema([IDS.field("a"), ("s", S)])))

    @sv.transform()
    def counted(t):
        total = t.agg(n=t.count())
        return memtable.join(total, memtable.a <= total.n).select("a", "s")

    source = str(tmp_path / "in")

    def add(*ids: int) -> None:
        deltalake.write_deltalake(source, _ids(*ids), mode="append")

    def job() -> Any:
        return write(counted(DeltaSource(source, name="t")))

    def unnamed(self: Any, v: dict, declared: list) -> Any:
        lf, types = named(self, v, declared)
        was = [expr.positional_type(t) for t in types]
        pairs = enumerate(zip(types, was, strict=True))
        cols = [expr.relabel(pl.col(f"c{i}"), *ts).alias(f"c{i}") for i, ts in pairs]
        return lf.select(cols), was

    named = engine.Translator.values
    add(*[1] * (old == "names"))
    with monkeypatch.context() as before:
        before.setattr(expr, "positional_name", lambda i: f"f{i}")
        before.setattr(engine, "unnamed", lambda t: False)
        before.setattr(engine.Translator, "values", unnamed)
        node = job()
        node.refresh(engine="polars")
        add(1)
        node.refresh(engine="polars")
    first = read()
    held = {r["a"]: r["s"] for r in first.to_pylist()}
    assert held[1] == ({"f0": 1, "f1": {"f0": "p"}} if old == "names" else {"x": None, "y": None})
    add(1)
    if old == "names":
        with pytest.raises(ResumeRefused, match="holds column 's' as struct<f0"):
            job().refresh(engine="polars")
        assert read().equals(first)
    else:
        job().refresh(engine="polars")
        assert sorted(read().to_pylist(), key=lambda r: r["a"]) == rows[:2]


@pytest.mark.parametrize("built_first", [True, False])
@pytest.mark.parametrize("built", [BUILT, None], ids=["a value", "a NULL"])
def test_a_list_of_a_tables_struct_and_a_built_one(built: Any, built_first: bool) -> None:
    """It stopped with Polars's own error, a cast of a struct by name (#7035)."""
    pytest.importorskip("sverify_polars")
    con = sv.connect(engine="polars")
    con.put("t", T)
    t = con.table("t")
    made = ibis.null().cast(BUILT_TYPE) if built is None else ibis.literal(built, type=BUILT_TYPE)
    items = [made, t.s] if built_first else [t.s, made]
    report = sv.verify(t.select("a", v=ibis.array(items)))
    assert report.verdict == sv.Verdict.PROVED
    out = report.run(con, "polars")
    assert names(out.schema.field("v").type) == [names(S)]
    got = {r["a"]: r["v"] for r in out.to_pylist()}
    assert got == {r["a"]: [built, r["s"]] if built_first else [r["s"], built] for r in ROWS}


def test_names_list_the_fields_of_structs_in_lists_and_maps() -> None:
    """Substrait's `NamedStruct` names every struct field, depth first, those
    inside a list or map too, as the readers count them
    (`_plan_read.nested_names`)."""
    schema = ibis.schema(
        {
            "l": "array<struct<w: int64, v: string>>",
            "m": "map<string, struct<k: int64>>",
            "s": "struct<x: int64, y: struct<z: string>>",
            "b": "string",
        }
    )
    assert struct_names(schema) == ["l", "w", "v", "m", "k", "s", "x", "y", "z", "b"]


PRICED = pa.struct(
    [("p", pa.decimal128(6, 2)), ("l", pa.list_(pa.struct([("q", pa.decimal128(4, 1))])))]
)
PRICES: list[dict[str, Any]] = [
    {"a": 1, "s": {"p": Decimal("1.25"), "l": [{"q": Decimal("3.5")}, None, {"q": None}]}},
    {"a": 2, "s": None},
    {"a": 3, "s": {"p": None, "l": None}},
    {"a": 4, "s": {"p": Decimal("-9999.99"), "l": []}},
]
FULL = {"p": Decimal("9999.99"), "l": [{"q": Decimal("-999.9")}, {"q": Decimal("0.0")}]}


@pytest.mark.parametrize("built", [FULL, None], ids=["a value", "a NULL"])
def test_a_built_struct_with_decimals_meets_a_tables(built: Any) -> None:
    """The plan writes a built decimal with 38 digits. Beside a table's struct of fewer, the run
    stopped, under a route that said `translated` (#7051). Each value is kept as it is."""
    pytest.importorskip("sverify_polars")
    con = sv.connect(engine="polars")
    con.put("t", pa.Table.from_pylist(PRICES, pa.schema([("a", pa.int64()), ("s", PRICED)])))
    t = con.table("t")
    made = ibis.null().cast(t.s.type()) if built is None else ibis.literal(built, type=t.s.type())
    rows = {r["a"]: r["s"] for r in PRICES}
    queries: dict[str, tuple[Any, dict[int, Any]]] = {
        "list": (ibis.array([t.s, made]), {a: [s, built] for a, s in rows.items()}),
        "built first": (ibis.array([made, t.s]), {a: [built, s] for a, s in rows.items()}),
        "coalesce": (ibis.coalesce(t.s, made), rows | {2: built}),
        "case": (ibis.cases((t.a < 3, made), else_=t.s), rows | {1: built, 2: built}),
    }
    for name, (value, want) in queries.items():
        report = sv.verify(t.select("a", v=value))
        assert report.verdict == sv.Verdict.PROVED, name
        got = {r["a"]: r["v"] for r in report.run(con, "polars").to_pylist()}
        assert got == want, name


@pytest.mark.parametrize("key", ["coalesce", "case"])
@pytest.mark.parametrize("rows", [[None, None], [{"p": 1}, {"p": 3}, {"p": None}, None, {"p": 1}]])
def test_a_join_on_a_built_struct(key: str, rows: list[Any]) -> None:
    """Polars panicked on a `when` of structs that a join's condition compares (PL-26): on a
    table's struct beside a wider one (#7051), and on any `CASE` of structs."""
    pytest.importorskip("sverify_polars")
    wide = key == "coalesce"  # the plan's own struct has 38 digits
    of = pa.struct([("p", pa.decimal128(6, 2) if wide else pa.int64())])
    con = sv.connect(engine="polars")
    left = [{"a": i, "k": k} for i, k in enumerate(rows)]
    con.put("t", pa.Table.from_pylist(left, pa.schema([("a", pa.int64()), ("k", of)])))
    right = [{"b": i, "k": k} for i, k in enumerate([{"p": 1}, {"p": 3}][: len(rows) - 1])]
    con.put("u", pa.Table.from_pylist(right, pa.schema([("b", pa.int64()), ("k", of)])))
    t, u = con.table("t"), con.table("u")
    if wide:
        one = ibis.literal({"p": Decimal(1)}, type=t.k.type())
        w = u.select("b", k=ibis.coalesce(u.k, one))
        joined = t.join(w, t.k == w.k).select(t.a, w.b)
        want = {(i, r["b"]) for i, k in enumerate(rows) for r in right if k == r["k"]}
    else:
        # It panicked where the `CASE` is NULL on every row.
        none = ibis.null().cast(t.k.type())
        joined = t.join(u, ibis.cases((t.a < 9, none), else_=t.k) == u.k).select(t.a, u.b)
        want = set()
    report = sv.verify(joined)
    assert report.verdict == sv.Verdict.PROVED
    assert {(r["a"], r["b"]) for r in report.run(con, "polars").to_pylist()} == want


#: A type for each field, and two values of it.
TYPED: dict[str, tuple[pa.DataType, list[Any]]] = {
    "string": (pa.string(), ["a", ""]),
    "integer": (pa.int64(), [1, -2]),
    "boolean": (pa.bool_(), [True, False]),
    "double": (pa.float64(), [1.5, -2.0]),
    "decimal": (pa.decimal128(6, 2), [Decimal("1.25"), Decimal("-9999.99")]),
    "date": (pa.date32(), [date(2027, 1, 2), date(1969, 12, 31)]),
    "timestamp": (pa.timestamp("us"), [datetime(2027, 1, 2, 3), datetime(1969, 12, 31)]),
    "list": (pa.list_(pa.string()), [["a", None], []]),
    "struct": (pa.struct([("x", pa.string()), ("y", pa.list_(pa.date32()))]),
               [{"x": "a", "y": [date(2027, 1, 2)]}, {"x": None, "y": None}]),
}  # fmt: skip


@pytest.mark.parametrize("kind", TYPED)
@pytest.mark.parametrize("empty", [False, True], ids=["a NULL", "an empty list"])
def test_a_built_struct_with_a_null_meets_a_tables(kind: str, empty: bool) -> None:
    """A NULL or an empty list in a built struct was an integer on Polars, so that the run
    stopped beside a table's struct of any other type, after `proved` (#7071)."""
    pytest.importorskip("sverify_polars")
    of, (one, two) = TYPED[kind]
    field = pa.list_(of) if empty else of
    s = pa.struct([("p", field), ("q", pa.int64())])
    some = [[one, None], [two]] if empty else [one, two]
    values = [{"p": p, "q": q} for q, p in enumerate([*some, None])]
    rows = dict(enumerate([*values, None, {"p": [] if empty else None, "q": 9}]))
    con = sv.connect(engine="polars")
    data = [{"a": a, "s": v} for a, v in rows.items()]
    con.put("t", pa.Table.from_pylist(data, pa.schema([("a", pa.int64()), ("s", s)])))
    t = con.table("t")
    built = {"p": [] if empty else None, "q": 9}
    made: Any = ibis.literal(built, type=t.s.type())
    queries: dict[str, tuple[Any, dict[int, Any]]] = {
        "list": (ibis.array([t.s, made]), {a: [v, built] for a, v in rows.items()}),
        "built first": (ibis.array([made, t.s]), {a: [built, v] for a, v in rows.items()}),
        "coalesce": (ibis.coalesce(t.s, made), rows | {3: built}),
        "case": (ibis.cases((t.a < 2, made), else_=t.s), rows | {0: built, 1: built}),
        "two built": (
            ibis.cases((t.a < 1, made), (t.a < 2, made), else_=t.s),
            rows | {0: built, 1: built},
        ),
        "its field": (ibis.coalesce(made.p, t.s.p), {
            a: built["p"] if empty or v is None else v["p"] for a, v in rows.items()
        }),
    }  # fmt: skip
    for name, (value, want) in queries.items():
        report = sv.verify(t.select("a", v=value))
        assert report.verdict == sv.Verdict.PROVED, name
        got = {r["a"]: r["v"] for r in report.run(con, "polars").to_pylist()}
        assert got == want, name


@pytest.mark.parametrize("rows", [0, 2])
def test_a_column_of_a_built_struct_with_a_null_meets_a_tables(rows: int) -> None:
    """The NULL keeps no type through a subquery, a `UNION ALL` and a join too (#7071)."""
    pytest.importorskip("sverify_polars")
    s = pa.struct([("p", pa.string()), ("q", pa.int64())])
    con = sv.connect(engine="polars")
    data = [{"a": a, "s": v} for a, v in enumerate([{"p": "a", "q": 1}, None][:rows])]
    con.put("t", pa.Table.from_pylist(data, pa.schema([("a", pa.int64()), ("s", s)])))
    t = con.table("t")
    null = {"p": None, "q": 1}
    made = t.select("a", s=ibis.literal(null, type=t.s.type()))
    both = made.filter(made.a >= 0)
    both = both.select("a", s=ibis.cases((both.a < 9, both.s), else_=both.s))
    report = sv.verify(both.union(t))
    assert report.verdict == sv.Verdict.PROVED
    got = sorted((r["a"], str(r["s"])) for r in report.run(con, "polars").to_pylist())
    assert got == sorted((r["a"], str(v)) for r in data for v in (null, r["s"]))
    u = made.view()
    report = sv.verify(t.join(u, t.s == u.s).select(t.a, b=u.a))
    assert report.verdict == sv.Verdict.PROVED
    assert report.run(con, "polars").num_rows == 0  # no row of the table has a NULL `p`


def test_structs_of_other_scales_are_refused() -> None:
    unify = pytest.importorskip("sverify_polars.expr").unify
    import polars as pl

    two, three = (pl.Struct([pl.Field("x", pl.Decimal(6, s))]) for s in (2, 3))
    with pytest.raises(UnsupportedError, match="scale=2.*scale=3"):
        unify(two, three, "list elements")
