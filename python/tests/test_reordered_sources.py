"""A view whose ties are open follows the order of its source's rows, which a
compaction, a rewritten file or the store's own merge may change. It is computed
as a whole at every refresh that reads a new version, so it stays its own
recomputation (ruling 559, #5689)."""

from dataclasses import replace

import ibis
import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _

import sverify as sv
from sverify._scan import Scan
from sverify.errors import RouteError
from sverify.incremental import Pipeline, Snapshot, SourceBatch
from sverify.io import Changes, DeltaSink, DeltaSource, IcebergSource, StaticSource, from_frame

pytestmark = pytest.mark.backend("duckdb")

GROUPS = range(3)
FILES = range(6)
"""Each file has a row of a group of its own and one tied row of each of
`GROUPS`: enough that a writer that names its files at random reads them in
another order after it has written them all again."""
SCHEMA = pa.schema({"g": pa.int64(), "id": pa.int64(), "score": pa.int64()})


def _table(rows) -> pa.Table:
    return pa.Table.from_pylist(
        [dict(zip(SCHEMA.names, r, strict=True)) for r in rows], schema=SCHEMA
    )


def _file(f: int) -> list[tuple[int, int, int]]:
    return [(100 + f, 10 * f, 0), *((g, 10 * f + g + 1, 7) for g in GROUPS)]


ROWS = [r for f in FILES for r in _file(f)]
OWN = "id % 10 = 0"
"""The rows in a group of their own."""


@sv.transform(requires={"t": [sv.unique("id")]})
def ranked(t):
    n = ibis.row_number().over(group_by="g", order_by=_.score.desc())
    return t.mutate(n=n).select("g", "id", "n")


@sv.transform()
def top(t):
    return t.order_by(_.score.desc()).limit(4)


@sv.transform()
def picked(t):
    return t.group_by("g").aggregate(id=_.id.arbitrary())


def _engine(name: str) -> str:
    if name != "duckdb":
        pytest.importorskip(f"sverify_{name}")
    return name


def _rows(node) -> list[tuple]:
    return sorted(tuple(r.values()) for r in node.to_arrow().to_pylist())


def _follows(node) -> bool:
    """The kept view is its recomputation over the rows the pipeline holds."""
    view, con = node._stage.view, node._stage.pipe.con
    return not view._differs(view.state, {t: con.get(t) for t in view.tables})


def _six_files(tmp_path) -> str:
    """A Delta table of a file for each of `FILES`, with its change feed on."""
    uri = str(tmp_path / "t")
    for f in FILES:
        feed = {"delta.enableChangeDataFeed": "true"} if f == 0 else None
        write_deltalake(uri, _table(_file(f)), mode="append", configuration=feed)
    return uri


def _delete(t: DeltaTable) -> None:
    t.delete(OWN)


def _update(t: DeltaTable) -> None:
    t.update(predicate=OWN, updates={"score": "1"})


def _merge(t: DeltaTable) -> None:
    new = _table([(g, i, 2) for g, i, _s in ROWS if i % 10 == 0] + [(200, 999, 0)])
    on = t.merge(new, "s.id = t.id", source_alias="s", target_alias="t")
    on.when_matched_update_all().when_not_matched_insert_all().execute()


def _compact(t: DeltaTable) -> None:
    t.optimize.compact()


def _z_order(t: DeltaTable) -> None:
    t.optimize.z_order(["score"])


def _reorder(t: DeltaTable) -> None:
    write_deltalake(t, _table(ROWS[::-1]), mode="overwrite")


def _compact_and_append(t: DeltaTable) -> None:
    t.optimize.compact()
    write_deltalake(t, _table([(200, 999, 0)]), mode="append")


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("view", [ranked, picked, top])
@pytest.mark.parametrize(
    "commit", [_delete, _update, _merge, _compact, _z_order, _reorder, _compact_and_append]
)
def test_a_commit_that_writes_files_again(commit, view, engine, tmp_path):
    """The audit passes at the refresh that reads the commit and at the next,
    and an audited refresh ends where a plain one does."""
    uri, engine = _six_files(tmp_path), _engine(engine)
    plain, audited = (view(DeltaSource(uri, name="t")) for _ in range(2))
    for node in (plain, audited):
        node.refresh(engine=engine)
    commit(DeltaTable(uri))
    report = str(plain.refresh(engine=engine))
    audited.refresh(engine=engine, audit=True)
    assert _follows(plain) and _follows(audited)
    assert _rows(plain) == _rows(audited)
    held = [n._stage.pipe.con.get("t") for n in (plain, audited)]
    assert all(isinstance(h, Scan) for h in held) and held[0].files == held[1].files
    assert "recomputed and diffed" in report
    assert view is top or "it may choose among tied rows; an ORDER BY that ends in a key" in report
    for node in (plain, audited):
        node.refresh(engine=engine, audit=True)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("view", [ranked, picked, top])
@pytest.mark.parametrize("commit", ["delete", "overwrite"])
def test_an_iceberg_commit_that_writes_files_again(commit, view, engine, tmp_path):
    sql = pytest.importorskip("pyiceberg.catalog.sql")
    catalog = sql.SqlCatalog("c", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
    catalog.create_namespace("db")
    table = catalog.create_table("db.t", schema=SCHEMA)
    for f in FILES:
        table.append(_table(_file(f)))
    node = view(IcebergSource(catalog, "db.t", name="t"))
    node.refresh(engine=_engine(engine))
    if commit == "delete":
        table.delete("score = 0")
    else:
        table.overwrite(_table(ROWS[::-1]))
    node.refresh(engine=engine)
    assert isinstance(node._stage.pipe.con.get("t"), Scan) and _follows(node)
    node.refresh(engine=engine, audit=True)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_an_order_without_ties_keeps_the_touched_groups(engine, tmp_path):
    """The way out that the report names."""

    @sv.transform(requires={"t": [sv.unique("id")]})
    def by_id(t):
        n = ibis.row_number().over(group_by="g", order_by=[_.score.desc(), _.id])
        return t.mutate(n=n).select("g", "id", "n")

    uri = str(tmp_path / "t")
    feed = {"delta.enableChangeDataFeed": "true"}
    write_deltalake(uri, _table(ROWS), configuration=feed)
    node = by_id(DeltaSource(uri, name="t"))
    node.refresh(engine=_engine(engine))
    DeltaTable(uri).delete("id = 0")
    assert "1 touched group(s) recomputed" in str(node.refresh(engine=engine, audit=True))


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("view", [ranked, picked, top])
@pytest.mark.parametrize("extra", [[], [(200, 999, 0)]])
def test_a_table_replaced_in_another_order(extra, view, engine):
    """The whole table is given again: the same rows, or one more in a group
    that no tie is in."""
    engine, after = _engine(engine), _table([*ROWS[::-1], *extra])
    static = StaticSource(_table(ROWS), name="t")
    read = [_table(ROWS)]
    frame = from_frame(lambda: read[0], name="t")
    nodes = [view(static), view(frame)]
    for node in nodes:
        node.refresh(engine=engine)
    static.replace(after, 1)
    read[0] = after
    for node in nodes:
        node.refresh(engine=engine)
        assert _follows(node)
        node.refresh(engine=engine, audit=True)
    fresh = view(StaticSource(after, name="t"))
    fresh.refresh(engine=engine)
    assert _rows(nodes[0]) == _rows(fresh)


class _Own:
    """A source of the user's own: the pipeline copies its rows."""

    name = "t"

    def __init__(self, rows: list[tuple[int, int, int]]) -> None:
        self.versions = [SourceBatch.from_snapshot(0, 0, _table(rows), why="the first")]

    def add(self, rows: list[tuple], **change: list[tuple]) -> None:
        """A version with `rows`, whose batch names `change`, or else holds them all."""
        end = len(self.versions)
        whole = SourceBatch.from_snapshot(end - 1, end, _table(rows), why="no feed")
        tables = {k: _table(v) for k, v in change.items()}
        feed = SourceBatch.from_changes(end - 1, end, assumes="mine", schema=SCHEMA, **tables)
        self.versions.append(replace(feed if change else whole, snapshot=whole.snapshot))

    def schema(self) -> pa.Schema:
        return SCHEMA

    def latest(self) -> int:
        return len(self.versions) - 1

    def snapshot(self, version: int | None = None) -> Snapshot:
        at = self.latest() if version is None else version
        table = self.versions[at].snapshot
        assert table is not None
        return Snapshot(version=at, table=table, facts=[])

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        end = self.latest() if until is None else until
        return SourceBatch.unchanged(since) if since == end else self.versions[end]


@pytest.mark.parametrize("audit", [False, True])
@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("view", [ranked, picked, top])
@pytest.mark.parametrize("change", ["insert", "delete", "reorder"])
def test_a_copied_source(change, view, engine, audit):
    """The store merges a change into its copy, which moves rows the change
    doesn't name; it takes a table of some size to show."""
    rows = [(i % 250, i, 7) for i in range(1500)]
    source = _Own(rows)
    node = view(source)
    node.refresh(engine=_engine(engine))
    if change == "insert":
        source.add([*rows, (3, 9999, 7)], inserts=[(3, 9999, 7)])
    elif change == "delete":
        source.add([r for r in rows if r[1] != 700], deletes=[rows[700]])
    else:
        source.add(rows[::-1])
    node.refresh(engine=engine, audit=audit)
    assert node.versions == {"t": 1} and _follows(node)
    node.refresh(engine=engine, audit=True)
    source.add([(5, 10000, 7)], inserts=[(5, 10000, 7)])
    node.refresh(engine=engine)
    assert _follows(node)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_view_over_a_view(engine):
    """The rows of a view's state move as a copied source's do."""
    con = sv.connect()
    con.create("t", ibis.Schema.from_pyarrow(SCHEMA), [(i % 250, i, 7) for i in range(1500)])
    pipe = Pipeline(con, _engine(engine))
    pipe.view("kept", con.table("t").filter(_.score > 0))
    n = ibis.row_number().over(group_by="g", order_by="score")
    tied = pipe.view("tied", con.table("kept").mutate(n=n))
    pipe.apply({"t": Changes(inserts=[(3, 9999, 7)])})
    assert tied.ties_open and tied.rows() == tied.recompute()


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("view", [ranked, picked, top])
def test_a_sink_refuses_open_ties(view, engine, tmp_path):
    """So no table stored by an earlier release holds such a view."""
    sink = DeltaSink(str(tmp_path / "out"))
    node = view(StaticSource(_table(ROWS), name="t")).write(sink)
    with pytest.raises(RouteError, match="not determined up to row order"):
        node.refresh(engine=_engine(engine))
    assert not (tmp_path / "out").exists()
