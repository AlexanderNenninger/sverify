"""A column added to a source that sets rows aside: a running job judges the rows with it from
then on, as a new one does (#6650, ruling 666)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import PreconditionError
from sverify.incremental import Snapshot, SourceBatch
from sverify.io import DeltaSink, DeltaSource, IcebergSink, IcebergSource

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

ENGINES = [*DUCKDB_POLARS, pytest.param("spark", marks=pytest.mark.spark)]
FORMATS = ["delta", "delta-feed", "iceberg"]
INT = pa.int64()
FIRST = pa.schema([("id", INT), ("v", INT)])
Row = dict[str, Any]


def table(of: pa.Schema, *rows: Row) -> pa.Table:
    return pa.Table.from_pylist(list(rows), schema=of)


class Lake:
    """The table `t`, and jobs over it that set rows aside."""

    def __init__(
        self, root: Any, kind: str = "delta-feed", rules: Sequence[Any] = (), policy: Any = ""
    ) -> None:
        self.root, self.kind, self.of = root, kind, FIRST
        self.rules: Any = rules or [sv.unique("id")]
        self.policy: Any = policy or "quarantine"
        if kind == "iceberg":
            sql = pytest.importorskip("pyiceberg.catalog.sql")
            self.catalog = sql.SqlCatalog(
                "c", uri=f"sqlite:///{root}/c.db", warehouse=f"file://{root}"
            )
            self.catalog.create_namespace("db")
            self.catalog.create_table("db.t", schema=FIRST)
        else:
            feed = {"delta.enableChangeDataFeed": "true"} if kind == "delta-feed" else None
            DeltaTable.create(f"{root}/t", FIRST, configuration=feed)

    def add(self, *rows: Row) -> None:
        if self.kind == "iceberg":
            self.catalog.load_table("db.t").append(table(self.of, *rows))
        else:
            write_deltalake(f"{self.root}/t", table(self.of, *rows), mode="append")

    def grow(self, *names: str) -> None:
        for name in names:
            self.of = self.of.append(pa.field(name, INT))
        if self.kind == "iceberg":
            from pyiceberg.types import LongType

            with self.catalog.load_table("db.t").update_schema() as u:
                for name in names:
                    u.add_column(name, LongType())
        else:
            write_deltalake(f"{self.root}/t", table(self.of), mode="append", schema_mode="merge")

    def set(self, where: str, column: str, value: int) -> None:
        """Rewrite the rows of `where`."""
        if self.kind == "iceberg":
            t = self.catalog.load_table("db.t")
            old = t.scan(row_filter=where).to_arrow().to_pylist()
            t.overwrite(table(self.of, *({**r, column: value} for r in old)), where)
        else:
            DeltaTable(f"{self.root}/t").update(updates={column: str(value)}, predicate=where)

    def source(self) -> Any:
        if self.kind == "iceberg":
            return IcebergSource(self.catalog, "db.t", name="t")
        return DeltaSource(f"{self.root}/t", name="t")

    def job(self, out: str) -> Any:
        @sv.transform(requires={"t": self.rules}, on_violation=self.policy)
        def kept(t: ibis.Table) -> ibis.Table:
            return t.select("id", "v")

        sink: Any = DeltaSink(f"{self.root}/{out}")
        if self.kind == "iceberg":
            sink = IcebergSink(self.catalog, f"db.{out}")
        return kept(self.source()).write(sink)


def in_order(rows: pa.Table) -> list[Row]:
    return sorted(
        (dict(sorted(r.items())) for r in rows.to_pylist()), key=lambda r: repr(list(r.items()))
    )


def holds(node: Any) -> tuple[list[Row], list[Row]]:
    """The rows of the node's sink, and those it set aside."""
    aside = node.quarantined("t")
    return (
        in_order(node.sink.source().snapshot().table),
        in_order(aside.drop([c for c in aside.column_names if c.startswith("_")])),
    )


def both(lake: Lake) -> None:
    lake.grow("more")
    lake.add(*({"id": 2, "v": 0, "more": m} for m in (1, 2, 3)))


def stored(lake: Lake) -> None:
    lake.grow("more")
    lake.add({"id": 1, "v": 0, "more": 1})


def alike(lake: Lake) -> None:
    lake.grow("more")
    lake.add(*({"id": 2, "v": 0, "more": 1} for _i in range(3)))


def two(lake: Lake) -> None:
    lake.grow("more", "less")
    lake.add({"id": 2, "v": 0, "more": 1, "less": 1}, {"id": 2, "v": 0, "more": 1, "less": 2})


def rewritten(lake: Lake) -> None:
    """The stored row gets a value, and so does one of the two set aside."""
    lake.grow("more")
    lake.set("id = 1", "more", 5)
    lake.add({"id": 1, "v": 0})


def empty(lake: Lake) -> None:
    lake.grow("more")


STEPS: dict[str, Callable[[Lake], None]] = {
    f.__name__: f for f in (both, stored, alike, two, rewritten, empty)
}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("kind", FORMATS)
@pytest.mark.parametrize("step", STEPS)
def test_a_running_a_restarted_and_a_new_job_agree(tmp_path, engine, kind, step) -> None:
    """At every step: `down` was stopped while the column was added, and `again` restarts at
    each refresh."""
    lake = Lake(tmp_path, kind)
    lake.add({"id": 1, "v": 0}, {"id": 3, "v": 1}, {"id": 3, "v": 2}, {"id": 4, "v": 1})
    running = lake.job("running")
    running.refresh(engine=engine)
    for name in ("down", "again"):
        lake.job(name).refresh(engine=engine)
    # What follows a new column: a row that repeats a key, and one that no longer does.
    later: list[Callable[[], None]] = [
        lambda: STEPS[step](lake),
        lambda: lake.add({"id": 4, "v": 1}, {"id": 5, "v": 1}),
        lambda: lake.set("id = 5", "more", 9),
        lambda: lake.add({"id": 5, "v": 1}),
    ]
    down = lake.job("down")
    for i, change in enumerate(later):
        change()
        running.refresh(engine=engine)
        again = lake.job("again")
        done = again.refresh(engine=engine)
        assert done.nodes[0].started.startswith("resumed from"), str(done)
        new = lake.job(f"new{i}")
        new.refresh(engine=engine)
        if not (i == 0 and step == "empty" and kind == "iceberg"):  # no snapshot, no version
            assert holds(running) == holds(again) == holds(new)
        if i:  # it catches up over the column and the rows after it
            down.refresh(engine=engine)
            assert holds(down) == holds(new)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("kind", FORMATS)
def test_the_rows_of_the_issue(tmp_path, engine, kind) -> None:
    lake = Lake(tmp_path, kind)
    lake.add({"id": 1, "v": 0})
    node = lake.job("out")
    node.refresh(engine=engine)
    stored(lake)
    done = node.refresh(engine=engine)
    aside = [{"id": 1, "more": 1, "v": 0}, {"id": 1, "more": None, "v": 0}]
    assert holds(node) == ([], aside)
    assert "schema: added more, read from now on" in str(done)
    # No column is new any more, and the source is read by its change again.
    lake.add({"id": 7, "v": 0, "more": 1})
    assert "schema:" not in str(node.refresh(engine=engine))


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_row_condition_alone_sets_aside_the_same_rows(tmp_path, engine) -> None:
    """The rows kept are the same, and those set aside have the column (R2)."""
    lake = Lake(tmp_path, rules=[_.v >= 0])
    lake.add({"id": 1, "v": 0}, {"id": 2, "v": -1})
    node = lake.job("out")
    node.refresh(engine=engine)
    lake.grow("more")
    lake.add({"id": 2, "v": -1, "more": 4}, {"id": 1, "v": 0, "more": 4})
    node.refresh(engine=engine)
    new = lake.job("new")
    new.refresh(engine=engine)
    aside = [{"id": 2, "more": 4, "v": -1}, {"id": 2, "more": None, "v": -1}]
    assert holds(node) == holds(new) == ([{"id": 1, "v": 0}] * 2, aside)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("restart", [False, True])
def test_a_job_that_holds_the_batch_holds_it(tmp_path, engine, restart) -> None:
    """Rows that differ in the added column alone break the key, also under `hold`."""
    lake = Lake(tmp_path, policy="hold")
    lake.add({"id": 1, "v": 0})
    node = lake.job("out")
    node.refresh(engine=engine)
    both(lake)
    for _i in range(2):
        if restart:
            node = lake.job("out")
        assert node.refresh(engine=engine).nodes[0].held
        assert in_order(node.sink.source().snapshot().table) == [{"id": 1, "v": 0}]
    DeltaTable(f"{tmp_path}/t").delete("more > 1")
    assert not node.refresh(engine=engine).nodes[0].held
    kept = [{"id": 1, "v": 0}, {"id": 2, "v": 0}]
    assert in_order(node.sink.source().snapshot().table) == kept


class Purged:
    """A source that forgets rows: a version has what was added since `purged`, and a change
    the rows added."""

    def __init__(self, *tables: pa.Table) -> None:
        self.name, self.tables, self.purged = "t", list(tables), 0

    def schema(self) -> pa.Schema:
        return self.tables[-1].schema

    def latest(self) -> int:
        return len(self.tables) - 1

    def snapshot(self, version: int | None = None) -> Snapshot:
        at = self.latest() if version is None else version
        of = self.tables[at].schema
        rows = [r for t in self.tables[self.purged : at + 1] for r in t.to_pylist()]
        return Snapshot(version=at, table=table(of, *rows), facts=[])

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        end = self.latest() if until is None else until
        rows = [r for t in self.tables[since + 1 : end + 1] for r in t.to_pylist()]
        of = self.tables[end].schema
        return SourceBatch.from_changes(
            since, end, inserts=table(of, *rows), assumes="the rows added", schema=of
        )


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("restart", [False, True])
def test_a_row_that_the_source_purged_has_null_in_the_column(tmp_path, engine, restart) -> None:
    """The job holds rows 1 and 2, of which the source has none left, and row 2 is set aside
    (R3). Restarted, the job knows it from the quarantine table alone."""

    @sv.transform(requires={"t": [_.v >= 0, sv.unique("id")]}, on_violation="quarantine")
    def kept(t: ibis.Table) -> ibis.Table:
        return t.select("id", "v")

    more = pa.schema([*FIRST, pa.field("more", INT)])
    source = Purged(table(FIRST, {"id": 1, "v": 0}, {"id": 2, "v": -1}))

    def job() -> Any:
        return kept(source).write(DeltaSink(tmp_path / "out"))

    node = job()
    node.refresh(engine=engine)
    source.tables.append(table(more, {"id": 1, "v": 0, "more": 1}, {"id": 2, "v": -1, "more": 1}))
    source.purged = 1
    if restart:
        node = job()
    node.refresh(engine=engine)
    old, new = {"id": 2, "more": None, "v": -1}, {"id": 2, "more": 1, "v": -1}
    if restart:
        # The sink has row 1, and its key alone is known.
        assert holds(node) == ([{"id": 1, "v": 0}], [{"id": 1, "more": 1, "v": 0}, new, old])
    else:
        ones = [{"id": 1, "more": 1, "v": 0}, {"id": 1, "more": None, "v": 0}]
        assert holds(node) == ([], [*ones, new, old])
    for _i in range(2):  # the quarantine table has each row once
        before = holds(node)
        source.tables.append(table(more, {"id": 9 + _i, "v": 0, "more": 1}))
        node = job()
        node.refresh(engine=engine)
        out, aside = holds(node)
        assert aside == before[1]
        assert len(out) == len(before[0]) + 1


@pytest.mark.parametrize("stop", ["quarantine", "sink", "after"])
@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_refresh_that_stops_applies_the_column_once(
    tmp_path, monkeypatch, engine, restart, stop
) -> None:
    """The write of the quarantine table or of the sink fails, or lands and then raises."""
    lake = Lake(tmp_path)
    lake.add({"id": 1, "v": 0}, {"id": 4, "v": 1})
    node = lake.job("out")
    node.refresh(engine=engine)
    stored(lake)
    name = "_write_quarantine" if stop == "quarantine" else "_write"
    write = getattr(DeltaSink, name)

    def fails(self: Any, *args: Any) -> Any:
        if stop == "after":
            write(self, *args)
        raise OSError("stopped here")

    with monkeypatch.context() as m:
        m.setattr(DeltaSink, name, fails)
        with pytest.raises(OSError, match="stopped here"):
            node.refresh(engine=engine)
    lake.add({"id": 4, "v": 1, "more": 2}, {"id": 5, "v": 1})
    if restart:
        node = lake.job("out")
    node.refresh(engine=engine)
    new = lake.job("new")
    new.refresh(engine=engine)
    assert holds(node) == holds(new)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_refused_batch_leaves_the_old_columns(tmp_path, engine) -> None:
    """A condition that raises refuses the batch with the new column, and the next refresh
    meets the column again."""
    lake = Lake(tmp_path)

    @sv.transform(requires={"t": [sv.unique("id")]}, on_violation="quarantine")
    def kept(t: ibis.Table) -> ibis.Table:
        return t.select("id", "v")

    @sv.transform(requires={"t": [_.v >= 0]}, on_violation="error")
    def positive(t: ibis.Table, u: ibis.Table) -> ibis.Table:
        return t.join(u.select("id"), "id").select("id", "v")

    lake.add({"id": 1, "v": 0})
    source = lake.source()
    node = positive(source, kept(source)).write(DeltaSink(tmp_path / "out"))
    node.refresh(engine=engine)
    lake.grow("more")
    lake.add({"id": 1, "v": 0, "more": 1}, {"id": 2, "v": -1})
    with pytest.raises(PreconditionError):
        node.refresh(engine=engine)
    DeltaTable(f"{tmp_path}/t").delete("id = 2")
    node.refresh(engine=engine)
    assert node.sink.source().snapshot().table.num_rows == 0


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_final_bucket_stays_as_it_is(tmp_path, engine, restart) -> None:
    """Row 7 is in a final bucket, and comes again with a value in the new column (R5)."""
    of = pa.schema([("id", INT), ("ts", pa.timestamp("us"))])
    path = f"{tmp_path}/t"

    def add(schema: pa.Schema, *given: tuple[int, ...]) -> None:
        day = datetime(2026, 1, 1)
        rows = [{"id": i, "ts": day + timedelta(hours=h), "more": m} for i, h, m in given]
        write_deltalake(path, table(schema, *rows), mode="append", schema_mode="merge")

    @sv.transform(
        requires={"t": [sv.unique("id"), sv.arrives_within("ts", "PT1H")]},
        on_violation="quarantine",
    )
    def hourly(t: ibis.Table) -> ibis.Table:
        return t.group_by(hour=t.ts.truncate("h")).aggregate(n=t.count())

    def job() -> Any:
        return hourly(DeltaSource(path, name="t")).write(DeltaSink(tmp_path / "out"))

    add(of, (7, 0, 0))
    node = job()
    node.refresh(engine=engine)
    for schema, row in ((of, (8, 4, 0)), (of.append(pa.field("more", INT)), (7, 5, 1))):
        add(schema, row)
        if restart:
            node = job()
        done = node.refresh(engine=engine)
        assert not done.nodes[0].held, str(done)
    out, aside = holds(node)
    assert [(r["hour"].hour, r["n"]) for r in out] == [(0, 1), (4, 1)]
    assert [r["more"] for r in aside] == [1, None]
