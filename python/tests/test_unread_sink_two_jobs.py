"""Two jobs run the same nodes, and the first node's sink can't be read back.

The next node then reads the rows from its job's memory (`_Kept`), whose
versions count that job's own writes. Two jobs can give one number to other
rows, so the record names their digest as well (#6086).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS

pytest.importorskip("deltalake")

from deltalake import DeltaTable, write_deltalake

from sverify.io import DeltaSink, DeltaSource, Sink, sink_from
from sverify.io._sink import _Kept

ROWS = pa.schema([("id", pa.int64()), ("v", pa.int64())])


@sv.transform()
def copy(t: ibis.Table) -> ibis.Table:
    return t.select("id", "v")


@sv.transform()
def total(t: ibis.Table) -> ibis.Table:
    return t.group_by("id").agg(v=t.v.sum())


class Recording(Sink):
    """A sink of one's own that records its contract and has no `source()`."""

    def __init__(self, held: dict[str, Any]):
        super().__init__("up")
        self.held = held

    def write(self, change: Any) -> None:
        self.held["record"] = change.contract

    def contract(self, version: int | None = None) -> Any:
        return self.held.get("record")


class Case:
    """A Delta table `a`, and jobs that write `up`, then `out` and `sums` from it."""

    def __init__(self, tmp_path: Any, out: Callable[[str], Sink], kind: str, read: Any):
        self.a, self.out, self.kind, self.read = str(tmp_path / "a"), out, kind, read
        self.held: dict[str, Any] = {}

    def put(self, *rows: tuple[int, int]) -> None:
        table = pa.Table.from_pylist([{"id": i, "v": v} for i, v in rows], ROWS)
        feed = {"delta.enableChangeDataFeed": "true"}
        write_deltalake(self.a, table, mode="append", configuration=feed)

    def rows(self, name: str) -> list[tuple[int, int]]:
        return sorted((r["id"], r["v"]) for r in self.read(name).to_pylist())

    def job(self, engine: str) -> Callable[[], Any]:
        sink = sink_from(lambda t: None, name="up") if self.kind == "fn" else Recording(self.held)
        up = DeltaSource(self.a, name="a").pipe(copy).write(sink)
        nodes = sv.group(
            up.pipe(copy).write(self.out("out")), up.pipe(total).write(self.out("sums"))
        )
        return lambda: nodes.refresh(engine=engine)


@pytest.fixture(params=["fn-delta", "recording-delta", "fn-iceberg"])
def case(request, tmp_path) -> Case:
    kind, table = request.param.split("-")
    if table == "delta":
        read = lambda name: DeltaTable(str(tmp_path / name)).to_pyarrow_table()  # noqa: E731
        return Case(tmp_path, lambda name: DeltaSink(str(tmp_path / name)), kind, read)
    sql = pytest.importorskip("pyiceberg.catalog.sql")
    from sverify.io import IcebergSink

    db = f"sqlite:///{tmp_path}/catalog.db"
    catalog = sql.SqlCatalog("test", uri=db, warehouse=f"file://{tmp_path}/warehouse")
    catalog.create_namespace("db")
    read = lambda name: catalog.load_table(f"db.{name}").scan().to_arrow()  # noqa: E731
    return Case(tmp_path, lambda name: IcebergSink(catalog, f"db.{name}"), kind, read)


def _right(case: Case, rows: list[tuple[int, int]]) -> None:
    sums: dict[int, int] = {}
    for i, v in rows:
        sums[i] = sums.get(i, 0) + v
    assert case.rows("out") == sorted(rows)
    assert case.rows("sums") == sorted(sums.items())


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_no_row_is_missing_where_two_jobs_give_one_number(case, engine):
    case.put((1, 1))
    x, y = case.job(engine), case.job(engine)
    x()
    y()
    rows = [(1, 1)]
    for new in ((2, 2), (1, 3)):
        case.put(new)
        rows.append(new)
        x()
        _right(case, rows)
    y()
    _right(case, rows)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_jobs_in_turn_and_restarts_keep_every_row(case, engine):
    case.put((1, 1))
    x, y = case.job(engine), case.job(engine)
    rows = [(1, 1)]
    for n, who in enumerate("xyyxrxryx", start=2):
        if who == "r":
            y = case.job(engine)
        (x if who == "x" else y)()
        _right(case, rows)
        rows.append((n % 3, n))
        case.put(rows[-1])
        if n % 4 == 0:  # a row that one of them has read goes away
            gone = rows.pop(0)
            DeltaTable(case.a).delete(f"id = {gone[0]} AND v = {gone[1]}")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_the_same_rows_are_written_once(case, engine):
    """Under whichever number: neither job replaces what the other wrote."""
    case.put((1, 1))
    x, y = case.job(engine), case.job(engine)
    x()
    y()
    case.put((2, 2))
    x()
    for _again in range(2):
        for job in (y, x):
            assert [w.mode for w in job().writes if w.contract.node != "up"] == ["skipped"] * 2


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_record_without_the_digest_is_not_taken_for_the_same_rows(case, monkeypatch, engine):
    """sverify 0.12 wrote the number alone."""
    case.put((1, 1))
    x = case.job(engine)
    with monkeypatch.context() as m:
        m.setattr(_Kept, "digest", None)
        old = case.job(engine)
        old()
        case.put((2, 2))
        old()
    x()
    _right(case, [(1, 1), (2, 2)])
    case.put((3, 3))
    x()
    _right(case, [(1, 1), (2, 2), (3, 3)])


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_two_jobs_see_an_empty_list_become_null(tmp_path, engine):
    """The digest took a NULL list for an empty one."""
    schema = pa.schema([("id", pa.int64()), ("a", pa.list_(pa.int64()))])
    a, out = str(tmp_path / "a"), str(tmp_path / "out")

    def put(value: list[int] | None) -> None:
        rows = pa.Table.from_pylist([{"id": 1, "a": value}, {"id": 2, "a": [5]}], schema)
        write_deltalake(a, rows, mode="overwrite")

    @sv.transform()
    def lists(t):
        return t.select("id", "a")

    @sv.transform()
    def missing(t):
        return t.select("id", none=t.a.isnull())

    def job() -> Any:
        up = DeltaSource(a, name="a").pipe(lists).write(sink_from(lambda t: None, name="up"))
        return up.pipe(missing).write(DeltaSink(out))

    put([])
    x, y = job(), job()
    x.refresh(engine=engine)
    y.refresh(engine=engine)
    put(None)
    for node in (x, y, job()):
        node.refresh(engine=engine)
        found = DeltaTable(out).to_pyarrow_table().to_pylist()
        assert {r["id"]: r["none"] for r in found} == {1: True, 2: False}
