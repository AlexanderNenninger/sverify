"""#1996: a pipeline reads a table with an unused map, struct or binary column,
as `verify` does (`ibis_substrait.prune`): refresh and a transform with
`requires` need not model a column no step mentions."""

import duckdb
import ibis
import pyarrow as pa
import pytest
from deltalake import write_deltalake
from ibis import _

import sverify as sv
from _pipelines import rows
from sverify._unsupported import Unsupported
from sverify.io import DeltaSource, StaticSource

#: Ibis types of the opaque columns `verify` reads (D67).
OPAQUE_DTYPES = {"map": "map<string, string>", "binary": "binary"}

OPAQUE = {
    "map": pa.array([[("a", "b")], []], pa.map_(pa.string(), pa.string())),
    "struct": pa.array([{"x": 1}, {"x": 2}]),
    "binary": pa.array([b"a", b"b"], pa.binary()),
}


def table(kind: str) -> pa.Table:
    return pa.table(
        {
            "id": pa.array([1, 2], pa.int64()),
            "amt": pa.array([3, 4], pa.int64()),
            "extra": OPAQUE[kind],
        }
    )


def static(kind: str, _path) -> StaticSource:
    return StaticSource(table(kind), name="t")


def delta(kind: str, path) -> DeltaSource:
    write_deltalake(
        str(path / "t"), table(kind), configuration={"delta.enableChangeDataFeed": "true"}
    )
    return DeltaSource(str(path / "t"))


SOURCES = [pytest.param(static, id="static"), pytest.param(delta, id="delta")]
KINDS = list(OPAQUE)


def totals(t):
    return t.group_by("id").aggregate(total=_.amt.sum())


@sv.transform(requires={"t": [_.amt >= 0, _.amt < 1_000_000]})
def bounded(t):
    return t.group_by("id").aggregate(total=_.amt.sum())


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("make", SOURCES)
def test_refresh_ignores_an_unused_opaque_column(make, kind, tmp_path):
    node = make(kind, tmp_path).pipe(totals)
    node.refresh()
    assert rows(node) == [(1, 3), (2, 4)]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("make", SOURCES)
def test_a_transform_with_requires_ignores_an_unused_opaque_column(make, kind, tmp_path):
    node = bounded(make(kind, tmp_path))
    node.refresh()
    assert rows(node) == [(1, 3), (2, 4)]


@pytest.mark.parametrize("kind", ["map", "binary"])
def test_a_carried_opaque_column_refreshes(kind):
    """A map or binary column the view carries passes through unchanged (D67)."""
    node = StaticSource(table(kind), name="t").pipe(lambda t: t.select("id", "extra"))
    node.refresh()
    assert [r[1] for r in rows(node)] == [
        list(v.items()) if isinstance(v, dict) else v for v in table(kind)["extra"].to_pylist()
    ]


def test_a_read_opaque_column_is_still_refused():
    with pytest.raises(Unsupported, match="ORDER BY it"):
        StaticSource(table("map"), name="t").pipe(lambda t: t.order_by("extra")).refresh()


@pytest.mark.parametrize("kind", list(OPAQUE_DTYPES))
def test_a_sql_condition_ignores_an_opaque_column_it_does_not_read(kind):
    """#1958: a SQL `requires` or `ensures` is lifted over the whole table, and
    proves over one with a map or binary column it does not read."""
    t = ibis.table({"id": "int64", "amt": "int64", "extra": OPAQUE_DTYPES[kind]}, name="t")
    report = sv.verify(
        t.select("id", "amt", "extra"),
        requires={"t": ['"id" IS NOT NULL', '"amt" >= 0']},
        ensures=['"id" IS NOT NULL', '"amt" >= 0'],
    )
    assert report.verdict == sv.Verdict.PROVED


FULL_JOINS = [
    "SELECT a.id, a.v, b.w FROM a FULL JOIN b ON a.id = b.id",
    "SELECT id, a.v, b.w FROM a FULL JOIN b USING (id)",
    "SELECT a.v, count(*) AS n FROM a FULL JOIN b ON a.id = b.id GROUP BY a.v",
    "SELECT a.v, b.w, x.w AS z FROM b LEFT JOIN a ON a.id = b.id FULL JOIN b x ON x.id = a.v",
    "SELECT q.v, b.w FROM (SELECT id AS k, * FROM a) q FULL JOIN b ON q.k = b.id",
    "SELECT a.v FROM (SELECT a.id, a.m, a.v FROM a) a FULL JOIN b ON a.id = b.id",
]


@pytest.mark.parametrize("query", FULL_JOINS)
def test_a_full_join_reads_beside_an_unused_opaque_column(query):
    """#6911: the left side's opaque columns can't take the NULLs of an unmatched row."""
    tables = {
        "a": pa.table({"b": [b"x", None], "id": [1, 2], "m": [b"y", b"z"], "v": [2, 3]}),
        "b": pa.table({"id": [2, 4], "w": [7, 8]}),
    }
    con = sv.connect("duckdb")
    raw = duckdb.connect()
    for name, t in tables.items():
        con.put(name, t)
        raw.register(name, t)
    report = sv.verify(query, tables={n: con.table(n).schema() for n in tables})
    got = report.run(con).to_pylist()
    want = raw.sql(query).to_arrow_table().to_pylist()
    assert sorted(map(repr, got)) == sorted(map(repr, want))


@pytest.mark.parametrize("output", ["a.id, a.b", "*", "a.id, a.b IS NULL AS n"])
def test_a_full_join_names_an_opaque_column_it_would_have_to_carry(output):
    tables = {"a": {"id": "int64", "b": "binary"}, "b": {"id": "int64"}}
    with pytest.raises(Unsupported, match="a.b has the type binary, which can't be carried"):
        sv.verify(f"SELECT {output} FROM a FULL JOIN b ON a.id = b.id", tables=tables)


LISTS = {
    "l": {"id": "int64", "bs": "array<binary>", "ms": "array<map<string, int64>>", "v": "int64"},
    "b": {"id": "int64", "w": "int64"},
}


def test_a_full_join_reads_beside_an_unused_list_of_an_opaque_type():
    query = "SELECT q.v, b.w FROM (SELECT id, bs, ms, v FROM l) q FULL JOIN b ON q.id = b.id"
    assert sv.verify(query, tables=LISTS).verdict == sv.Verdict.PROVED


@pytest.mark.parametrize("column", ["bs", "ms"])
def test_a_full_join_names_a_list_of_an_opaque_type(column):
    with pytest.raises(Unsupported, match=f"l.{column} has the type array<.*can't be carried"):
        sv.verify(f"SELECT l.{column}, b.w FROM l FULL JOIN b ON l.id = b.id", tables=LISTS)
