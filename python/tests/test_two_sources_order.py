"""Two jobs over two sources: a commit takes no source back (#5867, ruling 567)."""

from __future__ import annotations

import json
import shutil
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import ConcurrentWriteError

pytest.importorskip("deltalake")

from deltalake import DeltaTable, write_deltalake

from sverify.io import DeltaSink, DeltaSource, StaticSource, from_query

SCHEMA = pa.schema([("id", pa.int64())])
ROWS = pa.table({"id": [100]}, schema=SCHEMA)


@sv.transform()
def both(a, b):
    return a.union(b)


def _put(path, *ids):
    feed = {"delta.enableChangeDataFeed": "true"}
    table = pa.table({"id": list(ids)}, schema=SCHEMA)
    write_deltalake(str(path), table, mode="append", configuration=feed)


@pytest.fixture(params=["delta", "iceberg"])
def out(request, tmp_path):
    """A function that opens the sink, and one that reads its ids."""
    if request.param == "delta":
        path = str(tmp_path / "out")
        read = lambda: DeltaTable(path).to_pyarrow_table()  # noqa: E731
        return lambda: DeltaSink(path), lambda: sorted(read().column("id").to_pylist())
    sql = pytest.importorskip("pyiceberg.catalog.sql")
    from sverify.io import IcebergSink

    db = f"sqlite:///{tmp_path}/catalog.db"
    catalog = sql.SqlCatalog("test", uri=db, warehouse=f"file://{tmp_path}/warehouse")
    catalog.create_namespace("db")
    table = lambda: catalog.load_table("db.out").scan().to_arrow()  # noqa: E731
    return lambda: IcebergSink(catalog, "db.out"), lambda: sorted(table().column("id").to_pylist())


def _job(tmp_path, out):
    a, b = (DeltaSource(str(tmp_path / t), name=t) for t in "ab")
    return a, b, both(a, b).write(out[0]())


@pytest.fixture
def jobs(tmp_path, out):
    """X has read b's later rows and not a's, and Y the other way round."""
    _put(tmp_path / "a", 1)
    _put(tmp_path / "b", 100)
    xa, _xb, x = _job(tmp_path, out)
    _ya, yb, y = _job(tmp_path, out)
    x.refresh()
    y.refresh()
    _put(tmp_path / "a", 2)
    _put(tmp_path / "b", 101)
    _put(tmp_path / "b", 102)
    xa.latest = lambda: 0
    return x, y, yb


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_later_commit_keeps_what_the_other_job_read(jobs, out, monkeypatch, engine):
    x, y, yb = jobs
    x.refresh(engine=engine)
    assert out[1]() == [1, 100, 101, 102]
    latest, reads = yb.latest, []

    def lagging():
        reads.append(out[1]())
        return 0 if len(reads) == 1 else latest()

    yb.latest = lagging
    write = y.refresh(engine=engine).nodes[0].write
    assert reads == [[1, 100, 101, 102]] * 2  # the first try wrote nothing
    assert write.contract.sources == {"a": 1, "b": 2}
    assert out[1]() == [1, 2, 100, 101, 102]


def test_a_source_that_stays_behind_writes_nothing(jobs, out):
    x, y, yb = jobs
    x.refresh()
    latest, yb.latest = yb.latest, lambda: 0
    with pytest.raises(ConcurrentWriteError, match="a later state of b than this refresh read"):
        y.refresh()
    assert out[1]() == [1, 100, 101, 102]
    yb.latest = latest
    y.refresh()
    assert out[1]() == [1, 2, 100, 101, 102]


def test_a_commit_before_each_write_ends_after_two_tries(jobs, tmp_path, out, monkeypatch):
    x, y, _yb = jobs
    write, tries = type(y.sink).write, []

    def raced(self, change):
        if self is y.sink:
            tries.append(change)
            _put(tmp_path / "b", 200 + len(tries))
            x.refresh()
        return write(self, change)

    monkeypatch.setattr(type(y.sink), "write", raced)
    with pytest.raises(ConcurrentWriteError):
        y.refresh()
    assert len(tries) == 2
    monkeypatch.undo()
    y.refresh()
    assert out[1]() == [1, 2, 100, 101, 102, 201, 202]


def test_a_purged_source_loses_no_row_to_a_later_commit(tmp_path, out, monkeypatch):
    """X commits while Y writes, from a later read of the query, whose first row
    is purged by then. Y goes on from the sink, which alone has that row."""
    held = [100]

    def since(k):
        return pa.table({"id": [i for i in held if k is None or i > k]}, schema=SCHEMA)

    def job() -> Any:
        a = DeltaSource(str(tmp_path / "a"), name="a")
        return a, both(a, from_query(since, cursor_on="id", name="b")).write(out[0]())

    _put(tmp_path / "a", 1)
    (xa, x), (_ya, y) = job(), job()
    x.refresh()
    y.refresh()
    xa.latest = lambda: 0
    _put(tmp_path / "a", 2)
    commit = y.sink._commit

    def raced():
        if held == [100]:
            held.append(101)
            x.refresh()
            held.remove(100)
        return commit()

    monkeypatch.setattr(y.sink, "_commit", raced)
    y.refresh()
    assert out[1]() == [1, 2, 100, 101]


def test_a_second_try_is_one_run_of_the_lineage(jobs, tmp_path, out):
    x, y, yb = jobs
    x.refresh()
    latest, tries = yb.latest, []
    yb.latest = lambda: tries.append(1) or (0 if len(tries) == 1 else latest())
    log = tmp_path / "events.jsonl"
    y.refresh(lineage=str(log))
    assert len(tries) == 2
    events = [json.loads(line)["eventType"] for line in log.read_text().splitlines()]
    assert events == ["START", "COMPLETE"]


@sv.transform()
def same(b):
    return b.select("id")


@sv.transform(requires={"b": [_.id >= 0, _.id <= 1000]})
def total(b):
    return b.aggregate(id=b.id.sum().cast("int64"))


@pytest.mark.parametrize("node", [same, total])
@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_another_read_at_the_same_version_is_another_state(out, monkeypatch, engine, node):
    """Both jobs number their second read 2. Y read 101 and X, which commits while
    Y writes, 101 and 102 (#5914)."""
    held = [100]

    def job(upto) -> Any:
        def since(k):
            ids = [i for i in held if (k is None or i > k) and i <= upto[0]]
            return pa.table({"id": ids}, schema=SCHEMA)

        return node(from_query(since, cursor_on="id", name="b")).write(out[0]())

    upto = [100]
    x, y = job([1000]), job(upto)
    x.refresh(engine=engine)
    y.refresh(engine=engine)
    held += [101, 102]
    upto[0] = 101
    write, tries = type(y.sink).write, []

    def raced(self, change):
        if self is y.sink:
            tries.append(change)
            if len(tries) == 1:
                x.refresh(engine=engine)
                upto[0] = 1000
        return write(self, change)

    def right():
        return out[1]() == (held if node is same else [sum(held)])

    monkeypatch.setattr(type(y.sink), "write", raced)
    y.refresh(engine=engine)
    assert right()
    for late, new in ((y, 103), (x, 104)):
        held.append(new)
        late.refresh(engine=engine)
        assert right()


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_the_same_rows_at_an_older_version_are_not_behind(tmp_path, out, engine):
    """A caller numbers a `StaticSource`: one job may give the same rows a lower number."""
    _put(tmp_path / "a", 1)

    def job(version):
        a = DeltaSource(str(tmp_path / "a"), name="a")
        return both(a, StaticSource(ROWS, name="b", version=version)).write(out[0]())

    newer, older = job(version=2), job(version=1)
    newer.refresh(engine=engine)
    for n, node in enumerate([older, older, newer, older], 2):
        _put(tmp_path / "a", n)
        node.refresh(engine=engine)
        assert out[1]() == [*range(1, n + 1), 100]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("kind", ["another where", "created again"])
def test_replacing_one_source_takes_the_other_not_back(tmp_path, out, engine, kind):
    """Y's `a` is another table than the one X read, so Y replaces the rows. Its
    `b` is X's, and X has read more of it. A `where` in one job only is no case: the two jobs
    have other plans since #5677, and ruling 567 holds between jobs of one plan
    (`test_a_where_in_one_job_replaces_the_other_jobs_rows`)."""
    wheres: dict[str, tuple[str | None, str | None]] = {
        "another where": ("id < 1000", "id < 2000"),
        "created again": (None, None),
    }

    def job(where) -> Any:
        a = DeltaSource(str(tmp_path / "a"), name="a", where=where)
        b = DeltaSource(str(tmp_path / "b"), name="b")
        return b, both(a, b).write(out[0]())

    _put(tmp_path / "a", 1)
    _put(tmp_path / "b", 100)
    mine, theirs = wheres[kind]
    (_xb, x), (yb, y) = job(mine), job(theirs)
    x.refresh(engine=engine)
    y.refresh(engine=engine)
    _put(tmp_path / "b", 101)
    x.refresh(engine=engine)
    if kind == "created again":
        shutil.rmtree(tmp_path / "a")
        _put(tmp_path / "a", 2)
        yb, y = job(theirs)
    latest, yb.latest = yb.latest, lambda: 0
    with pytest.raises(ConcurrentWriteError, match="a later state of b than"):
        y.refresh(engine=engine)
    assert out[1]() == [1, 100, 101]
    yb.latest = latest
    y.refresh(engine=engine)
    assert out[1]() == [2 if kind == "created again" else 1, 100, 101]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_where_in_one_job_replaces_the_other_jobs_rows(tmp_path, out, engine):
    """A job whose source has a `where` has another plan than one without (#5677), so
    it replaces that job's rows without raising, though it has read less of `b`."""

    def job(where) -> Any:
        a = DeltaSource(str(tmp_path / "a"), name="a", where=where)
        b = DeltaSource(str(tmp_path / "b"), name="b")
        return b, both(a, b).write(out[0]())

    _put(tmp_path / "a", 1)
    _put(tmp_path / "b", 100)
    (_xb, x), (yb, y) = job(None), job("id < 2000")
    x.refresh(engine=engine)
    y.refresh(engine=engine)
    _put(tmp_path / "b", 101)
    x.refresh(engine=engine)
    latest, yb.latest = yb.latest, lambda: 0
    y.refresh(engine=engine)
    yb.latest = latest
    y.refresh(engine=engine)
    assert out[1]() == [1, 100, 101]


def _under(bound) -> dict[str, Any]:
    return {"requires": {"a": [_.id < bound], "b": [_.id < bound]}, "on_violation": "quarantine"}


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("kind", ["the clock", "other conditions"])
def test_a_node_that_is_computed_again_takes_no_source_back(tmp_path, out, engine, kind):
    """X has read more of both sources. Y has a reason of its own to replace the
    rows: its node reads the clock, or sets rows aside by other conditions."""

    def today(a, b):
        return a.union(b).mutate(d=ibis.today()).select("id", "d")

    def plain(a, b):
        return a.union(b)

    def job(bound) -> Any:
        a, b = (DeltaSource(str(tmp_path / t), name=t) for t in "ab")
        made = (
            sv.transform()(today) if kind == "the clock" else sv.transform(**_under(bound))(plain)
        )
        return a, b, a.pipe(made, b=b).write(out[0]())

    _put(tmp_path / "a", 1)
    _put(tmp_path / "b", 100)
    (_xa, _xb, x), (ya, yb, y) = job(1000), job(2000)
    x.refresh(engine=engine)
    y.refresh(engine=engine)
    latest = ya.latest, yb.latest
    ya.latest = yb.latest = lambda: 0
    _put(tmp_path / "a", 2)
    _put(tmp_path / "b", 101)
    x.refresh(engine=engine)
    with pytest.raises(ConcurrentWriteError, match="a later state of a, b than"):
        y.refresh(engine=engine)
    assert out[1]() == [1, 2, 100, 101]
    ya.latest, yb.latest = latest
    y.refresh(engine=engine)
    assert out[1]() == [1, 2, 100, 101]
