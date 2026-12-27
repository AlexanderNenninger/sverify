"""Sources and sinks written by users (`sverify.io.Source`, `Sink`, the
`from_*` helpers and `sink_from`) in pipelines, end to end, including a job
restarted against what its sinks recorded."""

import pickle
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable
from ibis import _

import sverify as sv
from _pipelines import rows
from sverify.errors import AuditError, PreconditionError
from sverify.io import (
    Batch,
    Changes,
    Contract,
    DeltaSink,
    DeltaSource,
    Sink,
    Snapshot,
    Source,
    SourceBatch,
    StaticSource,
    Storage,
    from_files,
    from_frame,
    from_query,
    sink_from,
)
from sverify.nodes import SinkKept


@sv.transform(requires={"payments": [_.amount >= 0]}, ensures=[_.amount > 10, _.amount.notnull()])
def big(payments):
    return payments.filter(payments.amount > 10)


@sv.transform()
def ids(t):
    return t.select(t.id)


class Feed:
    """A table that grows, read by a high-water mark on `ts`."""

    def __init__(self, rows):
        self.table = pa.Table.from_pylist(rows)

    def add(self, *rows):
        self.table = pa.concat_tables([self.table, pa.Table.from_pylist(list(rows))])

    def since(self, ts):
        if ts is None:
            return self.table
        return self.table.filter(pc.call_function("greater", [self.table["ts"], ts]))


def feed():
    return Feed([{"id": 1, "ts": 10, "amount": 30}, {"id": 2, "ts": 20, "amount": 5}])


# -- sources ---------------------------------------------------------------


def test_from_query_appends_by_its_cursor():
    f = feed()
    node = big(from_query(f.since, cursor_on="ts", name="payments"))
    node.refresh()
    assert rows(node) == [(1, 10, 30)]
    f.add({"id": 3, "ts": 30, "amount": 50})
    report = node.refresh()
    [entry] = report["big"].report.sources
    assert (entry.start, entry.end, entry.mode) == (1, 2, "change_feed")
    assert "appended to payments v1→v2" in entry.detail
    assert "assuming rows only arrive with a greater ts" in entry.detail
    assert rows(node) == [(1, 10, 30), (3, 30, 50)]
    # Nothing new: no new version.
    assert node.refresh()["big"].report.sources[0].mode == "unchanged"


def test_audit_catches_a_row_the_cursor_missed():
    f = feed()
    node = big(from_query(f.since, cursor_on="ts", name="payments"))
    node.refresh()
    f.add({"id": 3, "ts": 5, "amount": 70})  # late: below the cursor
    node.refresh()
    assert rows(node) == [(1, 10, 30)]  # missed, as the report warned
    # The error names the source and the assumption that broke, not sverify.
    named = "'payments'.*assumption broke: rows only arrive with a greater ts"
    with pytest.raises(AuditError, match=f"payments@v1: .*{named}") as e:
        node.refresh(audit=True)
    assert "issues" not in str(e.value)
    f.add({"id": 4, "ts": 40, "amount": 80})
    with pytest.raises(AuditError, match=f"payments@v1→v2: .*{named}"):
        node.refresh(audit=True)
    # Rows arriving after the cursor are not a mismatch.
    g = feed()
    ok = big(from_query(g.since, cursor_on="ts", name="payments"))
    ok.refresh()
    g.add({"id": 3, "ts": 30, "amount": 50})
    ok.refresh(audit=True)


def test_sources_of_your_own_pipe_into_steps():
    f = feed()
    node = from_query(f.since, cursor_on="ts", name="payments").pipe(big).pipe(ids)
    node.refresh()
    assert rows(node) == [(1,)]
    regions = from_frame(lambda: pa.table({"id": [1], "region": ["eu"]}), name="regions")
    out = regions.pipe(ids)
    out.refresh()
    assert rows(out) == [(1,)]


def test_preconditions_are_checked_on_the_rows():
    f = feed()
    node = big(from_query(f.since, cursor_on="ts", name="payments"))
    node.refresh()
    f.add({"id": 3, "ts": 30, "amount": -1})
    with pytest.raises(PreconditionError):
        node.refresh()
    assert node.versions == {"payments": 1}


def test_from_frame_diffs_full_reads():
    table = {"t": pa.table({"id": [1, 2], "ts": [1, 2], "amount": [30, 50]})}
    src = from_frame(lambda: table["t"], name="payments")
    node = big(src)
    node.refresh()
    table["t"] = pa.table({"id": [2, 3], "ts": [2, 3], "amount": [50, 60]})
    [entry] = node.refresh()["big"].report.sources
    assert (entry.mode, entry.inserts, entry.deletes) == ("snapshot_diff", 1, 1)
    assert "full reads" in entry.detail and "assuming" not in entry.detail
    assert rows(node) == [(2, 2, 50), (3, 3, 60)]
    # The same table again is no new version.
    assert node.refresh()["big"].report.sources[0].mode == "unchanged"
    assert src.latest() == 2


def test_a_source_of_changes_and_polars_frames():
    pl = pytest.importorskip("polars")
    batches = [
        Batch(table=pl.DataFrame({"id": [1, 2], "ts": [1, 2], "amount": [30, 40]}), cursor=1)
    ]
    later = [
        Batch(
            table=pl.DataFrame({"id": [3], "ts": [3], "amount": [50]}),
            cursor=2,
            kind="changes",
            deletes=pl.DataFrame({"id": [1], "ts": [1], "amount": [30]}),
        ),
    ]

    class Changes(Source):
        def read(self, since):
            n = 0 if since is None else since
            return batches[n] if n < len(batches) else None

    node = big(Changes("payments"))
    node.refresh()
    batches += later
    [entry] = node.refresh()["big"].report.sources
    assert (entry.inserts, entry.deletes) == (1, 1)
    assert rows(node) == [(2, 2, 40), (3, 3, 50)]


def test_a_schema_for_a_source_that_starts_empty():
    schema = pa.schema([("id", pa.int64()), ("ts", pa.int64()), ("amount", pa.int64())])
    f = Feed([])
    f.table = schema.empty_table()
    with pytest.raises(ValueError, match="give the source schema="):
        big(from_query(lambda s: None, cursor_on="ts", name="payments"))
    node = big(from_query(f.since, cursor_on="ts", name="payments", schema=schema))
    node.refresh()
    assert rows(node) == []
    f.add({"id": 1, "ts": 1, "amount": 20})
    node.refresh()
    assert rows(node) == [(1, 1, 20)]


class Down(Source):
    """A source whose server is down until `up` is set."""

    up = False

    def read(self, since):
        if not self.up:
            raise ConnectionError("server down")
        if since is not None:
            return None
        return Batch(table=pa.table({"id": [1], "ts": [1], "amount": [20]}), cursor=1)


def test_a_declared_schema_proves_without_reading():
    schema = pa.schema([("id", pa.int64()), ("ts", pa.int64()), ("amount", pa.int64())])
    src = Down("payments", schema=schema)
    node = big(src)
    assert src.schema() == schema
    with pytest.raises(ConnectionError):
        node.refresh()
    src.up = True
    node.refresh()
    assert rows(node) == [(1, 1, 20)]


def test_a_batch_in_another_schema_is_refused():
    f = feed()
    node = big(from_query(f.since, cursor_on="ts", name="payments"))
    node.refresh()
    f.table = pa.table({"id": [9], "ts": [99]})
    with pytest.raises(ValueError, match="does not fit the source's schema"):
        node.refresh()


def test_from_files_reads_new_files(tmp_path):
    drop = tmp_path / "drop"
    drop.mkdir()
    pq.write_table(pa.table({"id": [1], "ts": [1], "amount": [30]}), drop / "a.parquet")
    node = big(from_files(str(drop), name="payments"))
    node.refresh()
    pq.write_table(pa.table({"id": [2], "ts": [2], "amount": [40]}), drop / "b.parquet")
    (drop / "notes.txt").write_text("not a parquet file")
    [entry] = node.refresh()["big"].report.sources
    assert entry.inserts == 1 and "files are only added" in entry.detail
    assert rows(node) == [(1, 1, 30), (2, 2, 40)]
    node.refresh(audit=True)
    # A file rewritten in place is only noticed by an audit.
    pq.write_table(pa.table({"id": [1], "ts": [1], "amount": [31]}), drop / "a.parquet")
    with pytest.raises(AuditError):
        node.refresh(audit=True)


def test_from_files_reads_a_relative_path(tmp_path, monkeypatch):
    drop = tmp_path / "drop"
    drop.mkdir()
    pq.write_table(pa.table({"id": [1], "ts": [1], "amount": [30]}), drop / "a.parquet")
    monkeypatch.chdir(tmp_path)
    src = from_files("drop", name="payments")
    monkeypatch.chdir(drop)  # read from the directory named when built
    node = big(src)
    node.refresh()
    assert rows(node) == [(1, 1, 30)]


class Versioned:
    """A table format of its own: the full protocol, with the helpers."""

    def __init__(self):
        self.name = "payments"
        self.versions = [pa.table({"id": [1], "ts": [1], "amount": [30]})]

    def schema(self):
        return self.versions[-1].schema

    def latest(self):
        return len(self.versions) - 1

    def snapshot(self, version=None):
        v = self.latest() if version is None else version
        return Snapshot(version=v, table=self.versions[v], facts=[])

    def changes(self, since, until=None):
        end = self.latest() if until is None else until
        if end == since:
            return SourceBatch.unchanged(since)
        if since == 0:
            return SourceBatch.from_snapshot(since, end, self.versions[end], why="no log")
        new = self.versions[end].slice(self.versions[since].num_rows)
        return SourceBatch.from_changes(since, end, inserts=new, assumes="Δ from the log")


def test_a_versioned_source_built_with_the_batch_helpers():
    src = Versioned()
    node = big(src)
    node.refresh()
    src.versions.append(
        pa.concat_tables([src.versions[0], pa.table({"id": [2], "ts": [2], "amount": [40]})])
    )
    [entry] = node.refresh()["big"].report.sources
    assert (entry.mode, entry.detail) == ("recomputed", "no log; Δ = snapshot v1 − state")
    src.versions.append(
        pa.concat_tables([src.versions[1], pa.table({"id": [3], "ts": [3], "amount": [50]})])
    )
    [entry] = node.refresh()["big"].report.sources
    assert (entry.mode, entry.detail, entry.inserts) == ("change_feed", "Δ from the log", 1)
    assert rows(node) == [(1, 1, 30), (2, 2, 40), (3, 3, 50)]


# -- sinks -----------------------------------------------------------------


class ParquetSink(Sink):
    """The docs' example: a Parquet file and its contract next to it."""

    def __init__(self, path):
        super().__init__(Path(path).stem, location=str(path))
        self.path = Path(path)
        self.record = self.path.with_suffix(".contract.json")
        self.changes = []

    def contract(self, version=None):
        if not self.record.exists():
            return None
        return Contract.from_json(self.record.read_text())

    def write(self, change):
        self.changes.append((change.replace, change.inserts.num_rows, change.deletes.num_rows))
        pq.write_table(change.table, self.path)
        self.record.write_text(change.contract.to_json())


def payments_source():
    return StaticSource(pa.table({"id": [1, 2], "ts": [1, 2], "amount": [30, 5]}), name="payments")


def test_sink_from_writes_each_state_once():
    written = []
    src = payments_source()
    node = big(src).write(sink_from(written.append, name="big"))
    first = node.refresh().writes[0]
    assert (first.mode, first.version, first.inserts) == ("overwrite", None, 1)
    assert node.refresh().writes[0].mode == "skipped"
    src.apply(Changes(inserts=[(3, 3, 50)]))
    node.refresh()
    assert [t.num_rows for t in written] == [1, 2]
    # Proved NOT NULL columns are not nullable in what the sink gets.
    assert written[0].schema.field("amount").nullable is False


def test_a_callback_that_raised_gets_the_rows_again():
    """#5761: it had stored the rows of the failed refresh, and the source went back to
    the rows before, so it was never called again."""
    held, fail = [], [False]

    def save(table):
        held[:] = table["id"].to_pylist()
        if fail[0]:
            raise OSError("connection reset after the commit")

    src = payments_source()
    node = big(src).write(sink_from(save, name="big"))
    node.refresh()
    src.apply(Changes(inserts=[(3, 3, 50)]))
    fail[0] = True
    with pytest.raises(OSError, match="after the commit"):
        node.refresh()
    assert sorted(held) == [1, 3]
    fail[0] = False
    src.apply(Changes(deletes=[(3, 3, 50)]))
    assert node.refresh().writes[0].mode == "overwrite"
    assert held == [1]
    assert node.refresh().writes[0].mode == "skipped"


def test_a_sink_of_its_own_gets_the_change(tmp_path):
    src = payments_source()
    sink = ParquetSink(tmp_path / "big.parquet")
    node = big(src).write(sink)
    node.refresh()
    src.apply(Changes(inserts=[(3, 3, 50)], deletes=[(1, 1, 30)]))
    w = node.refresh().writes[0]
    assert (w.mode, w.inserts, w.deletes) == ("update", 1, 1)
    assert sink.changes == [(True, 1, 0), (False, 1, 1)]
    assert pq.read_table(sink.path).to_pylist() == [{"id": 3, "ts": 3, "amount": 50}]
    assert str(w) == "big from payments@v1: update, 1 row(s) written, 1 deleted"
    assert f"stored in {sink.path}" in str(node.status())


def test_a_restarted_job_skips_what_its_sink_committed(tmp_path):
    src = payments_source()
    big(src).write(ParquetSink(tmp_path / "big.parquet")).refresh()
    again = ParquetSink(tmp_path / "big.parquet")
    node = big(payments_source()).write(again)
    assert node.refresh().writes[0].mode == "skipped"
    assert again.changes == []


class AtomicParquetSink(ParquetSink):
    """A sink that opts in to resume (ruling 430): its `source()` reads the
    rows it wrote, and its write is taken to commit rows and record together."""

    writes_atomically = True

    def source(self):
        if not self.path.exists():
            return None
        return StaticSource(pq.read_table(self.path), name=self.name)


def test_a_sink_with_writes_atomically_resumes_a_restarted_job(tmp_path):
    big(payments_source()).write(AtomicParquetSink(tmp_path / "big.parquet")).refresh()
    node = big(payments_source()).write(AtomicParquetSink(tmp_path / "big.parquet"))
    out = node.refresh()["big"]
    assert out.started is not None and out.started.startswith("resumed from")
    assert out.write is not None and out.write.mode == "skipped"
    fresh = big(payments_source())
    fresh.refresh()
    assert rows(node) == rows(fresh) == [(1, 1, 30)]


def test_a_record_without_conditions_is_computed_once_and_then_resumed(tmp_path):
    """A record an older sverify wrote, without `conditions`, is computed
    again once; the write records the conditions, so the next restart
    resumes (ruling 412, ruling 430 S5)."""
    path = tmp_path / "big.parquet"
    big(payments_source()).write(AtomicParquetSink(path)).refresh()
    sink = AtomicParquetSink(path)
    record = sink.contract()
    assert record is not None and record.conditions is not None
    sink.record.write_text(replace(record, conditions=None).to_json())
    out = big(payments_source()).write(AtomicParquetSink(path)).refresh()["big"]
    assert out.started is not None
    assert out.started.startswith("computed: the record predates the conditions")
    record = sink.contract()
    assert record is not None and record.conditions is not None
    again = big(payments_source()).write(AtomicParquetSink(path)).refresh()["big"]
    assert again.started is not None and again.started.startswith("resumed from")


def test_a_sink_without_writes_atomically_computes_a_restarted_job_again(tmp_path):
    big(payments_source()).write(ParquetSink(tmp_path / "big.parquet")).refresh()
    out = big(payments_source()).write(ParquetSink(tmp_path / "big.parquet")).refresh()["big"]
    assert out.started == "computed"


def test_a_record_that_changes_while_the_rows_are_read_is_not_resumed(tmp_path):
    big(payments_source()).write(AtomicParquetSink(tmp_path / "big.parquet")).refresh()

    class Raced(AtomicParquetSink):
        reads = 0

        def contract(self, version=None):
            c = super().contract(version)
            Raced.reads += 1
            # Another commit lands while the rows are read: the read after
            # them sees another record.
            return replace(c, epoch=c.epoch + 1) if c is not None and Raced.reads == 3 else c

    out = big(payments_source()).write(Raced(tmp_path / "big.parquet")).refresh()["big"]
    assert Raced.reads >= 3
    assert out.started == "computed"


def test_a_restarted_job_with_another_plan_overwrites_its_sink(tmp_path):
    big(payments_source()).write(ParquetSink(tmp_path / "big.parquet")).refresh()
    # Same source version, so the same epoch: only the plan tells them apart.
    again = ParquetSink(tmp_path / "big.parquet")
    node = ids(payments_source()).write(again)
    w = node.refresh().writes[0]
    assert (w.mode, w.inserts) == ("overwrite", 2)
    assert again.changes == [(True, 2, 0)]
    # A view's rows come in no particular order.
    assert sorted(r["id"] for r in pq.read_table(again.path).to_pylist()) == [1, 2]
    assert node.refresh().writes[0].mode == "skipped"


def test_nodes_read_a_stored_node_from_what_was_written(tmp_path):
    src = payments_source()
    stored = big(src).write(ParquetSink(tmp_path / "big.parquet"))
    out = ids(stored)
    out.refresh()
    src.apply(Changes(inserts=[(3, 3, 50)]))
    [entry] = out.refresh()["ids"].report.sources
    assert (entry.mode, entry.inserts) == ("change_feed", 1)
    assert entry.detail == "Δ as written to big v1→v2"
    assert rows(out) == [(1,), (3,)]


class Log(Source):
    """A log read by sequence number: the cursor is the number of entries
    read, and it lasts across processes."""

    def __init__(self, entries, *, durable=True, schema=None):
        super().__init__("payments", assumes="entries are only appended", schema=schema)
        self.entries, self.durable, self.reads = entries, durable, []

    def read(self, since):
        self.reads.append(since)
        new = self.entries[since or 0 :]
        if not new:
            return None
        return Batch(table=pa.Table.from_pylist(new), cursor=len(self.entries))

    def restore(self, cursor):
        if not self.durable or cursor > len(self.entries):
            return None
        self.reads.append(("restore", cursor))
        return pa.Table.from_pylist(self.entries[:cursor])


def entries():
    return [{"id": 1, "ts": 10, "amount": 30}, {"id": 2, "ts": 20, "amount": 5}]


def test_a_restarted_job_resumes_from_the_cursor_its_sink_recorded(tmp_path):
    log = entries()

    def job():
        src = Log(log)
        return src, big(src).write(DeltaSink(str(tmp_path / "big")))

    _, node = job()
    node.refresh()
    log.append({"id": 3, "ts": 30, "amount": 50})
    node.refresh()
    recorded = DeltaSource(str(tmp_path / "big")).contract()
    assert recorded is not None and recorded.cursors == {"payments": 3}
    log.append({"id": 4, "ts": 40, "amount": 70})
    src, restarted = job()
    out = restarted.refresh()["big"]
    # The table as of the cursor, then only the entry after it (the read
    # before is for the schema).
    assert src.reads[-2:] == [("restore", 3), 3]
    assert out.started is not None and out.started.startswith("resumed from")
    w = out.write
    assert w is not None and (w.mode, w.inserts, w.deletes) == ("merge", 1, 0)
    assert w.contract.sources == {"payments": 3} and w.contract.cursors == {"payments": 4}
    assert sorted(
        r["id"] for r in DeltaTable(str(tmp_path / "big")).to_pyarrow_table().to_pylist()
    ) == [1, 3, 4]
    assert restarted.refresh().writes[0].mode == "skipped"


def test_a_restarted_job_with_nothing_new_skips_its_commit(tmp_path):
    log = entries()
    big(Log(log)).write(DeltaSink(str(tmp_path / "big"))).refresh()
    src = Log(log)
    w = big(src).write(DeltaSink(str(tmp_path / "big"))).refresh().writes[0]
    assert (w.mode, w.contract.sources) == ("skipped", {"payments": 1})
    assert src.reads[-2:] == [("restore", 2), 2]


def test_of_two_sinks_the_one_further_ahead_resumes(tmp_path):
    log = entries()

    def nodes(src):
        a = big(src).write(DeltaSink(str(tmp_path / "a")))
        b = ids(src).write(DeltaSink(str(tmp_path / "b")))
        return a, b

    src = Log(log)
    a, b = nodes(src)
    sv.group(a, b).refresh()
    log.append({"id": 3, "ts": 30, "amount": 50})
    b.refresh()  # b is at payments v2, a at v1
    a, b = nodes(Log(log))
    out = sv.group(a, b).refresh()
    assert out["b"].started is not None and out["b"].started.startswith("resumed from")
    w = out["a"].write
    # The source is at b's read, so a catches up from its own record (#5358).
    assert w is not None and (w.mode, w.contract.sources) == ("merge", {"payments": 2})
    assert out["b"].write is not None and out["b"].write.mode == "skipped"


def test_a_stale_cursor_reads_the_whole_table_again(tmp_path):
    log = entries()
    big(Log(log)).write(DeltaSink(str(tmp_path / "big"))).refresh()
    del log[1:]  # the log was truncated: cursor 2 is gone
    src = Log(log)
    w = big(src).write(DeltaSink(str(tmp_path / "big"))).refresh().writes[0]
    assert src.reads == [None, 1]
    assert (w.mode, w.contract.sources) == ("overwrite", {"payments": 2})
    assert DeltaTable(str(tmp_path / "big")).to_pyarrow_table()["id"].to_pylist() == [1]


def test_from_query_resumes_from_a_timestamp_cursor(tmp_path):
    from datetime import datetime

    t0 = datetime(2026, 11, 3, 12, 0)
    f = Feed([{"id": 1, "ts": t0, "amount": 30}])

    def job():
        src = from_query(f.since, cursor_on="ts", name="payments")
        return big(src).write(DeltaSink(str(tmp_path / "big")))

    job().refresh()
    recorded = DeltaSource(str(tmp_path / "big")).contract()
    assert recorded is not None
    assert recorded.cursors == {
        "payments": {"on": "ts", "value": {"$cursor": "datetime", "value": t0.isoformat()}}
    }
    f.add({"id": 2, "ts": datetime(2026, 11, 3, 12, 1), "amount": 40})
    w = job().refresh().writes[0]
    assert (w.mode, w.inserts, w.contract.sources) == ("merge", 1, {"payments": 2})


def test_from_query_restarted_on_another_column_reads_the_whole_table(tmp_path):
    """#4320 (H18): the recorded cursor is a value of `ts`; read as one of
    `id` it would replay rows the sink holds."""
    f = feed()

    def job(on):
        def since(value):
            t = f.table
            return t if value is None else t.filter(pc.call_function("greater", [t[on], value]))

        src = from_query(since, cursor_on=on, name="payments")
        return big(src).write(DeltaSink(str(tmp_path / "big")))

    job("ts").refresh()
    f.add({"id": 3, "ts": 30, "amount": 50})
    w = job("id").refresh().writes[0]
    assert w.mode == "overwrite"
    ids = DeltaTable(str(tmp_path / "big")).to_pyarrow_table()["id"].to_pylist()
    assert sorted(ids) == [1, 3]


def test_from_query_resumes_from_a_nanosecond_cursor(tmp_path):
    """#4320 (H29): a datetime would drop the nanosecond, and the restarted
    job would read the last row again."""
    pytest.importorskip("pandas")
    ns = pa.timestamp("ns")
    table = pa.table({"id": [1], "ts": pa.array([1_700_000_000_000_000_001], ns), "amount": [30]})

    def since(ts):
        if ts is None:
            return table
        return table.filter(pc.call_function("greater", [table["ts"], pa.scalar(ts, ns)]))

    def job():
        src = from_query(since, cursor_on="ts", name="payments")
        # Delta's reader takes no nanosecond column: the sink holds none.
        return ids(src).write(DeltaSink(str(tmp_path / "ids")))

    job().refresh()
    assert job().refresh().writes[0].mode == "skipped"


def test_from_query_refuses_a_null_cursor(tmp_path):
    """#4320 (H52): no high-water mark reads a row whose cursor is NULL; an
    all-NULL batch would be read again on every refresh."""
    schema = pa.schema([("id", pa.int64()), ("ts", pa.int64()), ("amount", pa.int64())])
    table = pa.Table.from_pylist([{"id": 1, "ts": None, "amount": 30}], schema=schema)
    with pytest.raises(ValueError, match="NULL ts"):
        big(from_query(lambda ts: table, cursor_on="ts", name="payments")).refresh()


def test_from_query_audits_a_source_with_no_rows(tmp_path):
    """#4320 (H53): `fn` returns None for no rows, as the docstring allows."""
    schema = pa.schema([("id", pa.int64()), ("ts", pa.int64()), ("amount", pa.int64())])
    src = from_query(lambda ts: None, cursor_on="ts", name="payments", schema=schema)
    node = big(src).write(DeltaSink(str(tmp_path / "big")))
    node.refresh()
    assert node.refresh(audit=True).writes[0].mode == "skipped"


def test_from_files_resumes_after_a_file_it_read_is_gone(tmp_path):
    drop = tmp_path / "drop"
    drop.mkdir()
    pq.write_table(pa.table({"id": [1], "ts": [1], "amount": [30]}), drop / "a.parquet")

    def job():
        src = from_files(str(drop), name="payments")
        return big(src).write(DeltaSink(str(tmp_path / "big")))

    job().refresh()
    pq.write_table(pa.table({"id": [2], "ts": [2], "amount": [40]}), drop / "b.parquet")
    w = job().refresh().writes[0]
    assert (w.mode, w.inserts, w.contract.sources) == ("merge", 1, {"payments": 2})
    (drop / "a.parquet").unlink()
    w = job().refresh().writes[0]
    assert (w.mode, w.inserts, w.contract.sources) == ("skipped", 0, {"payments": 2})


@pytest.mark.parametrize(
    "cursor",
    [
        None,
        3,
        "x",
        [1, "a"],
        (1, 2),
        {"a": 1, "$cursor": 2},
        __import__("decimal").Decimal("1.50"),
        b"\x00\xff",
        __import__("datetime").date(2026, 1, 2),
        __import__("datetime").datetime(2026, 1, 2, 3, 4, 5, 6),
    ],
)
def test_cursors_round_trip_through_json(cursor):
    import json

    from sverify.io._common import cursor_json, cursor_value

    assert cursor_value(json.loads(json.dumps(cursor_json(cursor)))) == cursor


def test_a_cursor_without_json_form_is_not_recorded():
    from sverify.io._common import UNRECORDED, cursor_json

    assert cursor_json(float("nan")) is UNRECORDED
    assert cursor_json([object()]) is UNRECORDED


def test_a_restarted_job_numbers_versions_above_the_recorded_ones(tmp_path):
    log = entries()

    def job():
        src = Log(log, durable=False)
        return big(src).write(DeltaSink(str(tmp_path / "big")))

    node = job()
    node.refresh()
    log.append({"id": 3, "ts": 30, "amount": 50})
    node.refresh()
    recorded = DeltaSource(str(tmp_path / "big")).contract()
    assert recorded is not None and recorded.sources == {"payments": 2}
    # The restarted job reads the table again: version 3, and the sink
    # overwrites rather than skipping a state it never wrote.
    restarted = job()
    w = restarted.refresh().writes[0]
    assert (w.mode, w.contract.sources) == ("overwrite", {"payments": 3})
    assert DeltaTable(str(tmp_path / "big")).transaction_version("sverify:big") == 3
    assert restarted.refresh().writes[0].mode == "skipped"


def test_versions_continue_through_a_stored_node_in_memory(tmp_path):
    f = feed()

    def job():
        src = from_query(f.since, cursor_on="ts", name="payments")
        mid = big(src).write(sink_from(lambda t: None, name="mid"))
        return ids(mid).write(DeltaSink(str(tmp_path / "ids")))

    node = job()
    node.refresh()
    f.add({"id": 3, "ts": 30, "amount": 50})
    node.refresh()
    restarted = job()
    # The same rows under another number: their digest tells (#6086).
    w = restarted.refresh()["ids"].write
    assert w is not None and w.mode == "skipped"
    f.add({"id": 4, "ts": 40, "amount": 60})
    w = restarted.refresh()["ids"].write
    assert w is not None and w.mode == "merge" and w.contract.sources == {"mid": 4}


def test_a_contract_with_fields_it_does_not_know():
    c = Contract(node="v", plan="p", sources={"t": 1}, epoch=1, not_null=[], checks={}, unique=[])
    text = c.to_json().replace('"node"', '"later": 1, "node"')
    assert Contract.from_json(text) == c


# -- storage ---------------------------------------------------------------


def test_storage_keeps_secrets_out_of_repr_and_renews_them(tmp_path):
    fixed = Storage({"AWS_REGION": "eu-central-1", "AWS_SECRET_ACCESS_KEY": "s3cr3t"})
    assert "s3cr3t" not in repr(fixed)
    assert repr(fixed) == "Storage(AWS_REGION, AWS_SECRET_ACCESS_KEY)"
    calls = []

    def fresh():
        calls.append(1)
        return {}

    s = Storage(fresh)
    assert repr(s).startswith("Storage(") and "fresh" in repr(s)
    sink = DeltaSink(str(tmp_path / "big"), storage_options=s)
    node = big(payments_source()).write(sink)
    node.refresh()
    before = len(calls)
    node.refresh()
    assert len(calls) > before  # called again for every table opened
    # A function can be given directly too.
    src = DeltaSource(str(tmp_path / "big"), storage_options=dict)
    assert src.latest() == DeltaTable(str(tmp_path / "big")).version()


def test_a_storage_with_a_function_pickles_without_its_results():
    s = Storage(dict)
    assert pickle.loads(pickle.dumps(s)).options() == {}


# -- a source that cannot restore, across processes (#889, #965) ------------


def frame(rows: list[dict]) -> pa.Table:
    return pa.Table.from_pylist(
        rows, schema=pa.schema([("id", pa.int64()), ("ts", pa.int64()), ("amount", pa.int64())])
    )


def frame_job(tmp_path, table: dict):
    """What one process builds: a `from_frame` source read from `table["t"]`."""
    src = from_frame(lambda: table["t"], name="payments")
    return big(src).write(DeltaSink(str(tmp_path / "big")))


def sink_ids(tmp_path) -> list[int]:
    return sorted(r["id"] for r in DeltaTable(str(tmp_path / "big")).to_pyarrow_table().to_pylist())


def test_a_new_process_resumes_an_unchanged_from_frame_source(tmp_path):
    """#889: three refreshes, each in a new process, of an unchanged
    `from_frame` source: the first writes, the others resume and write
    nothing."""
    table = {"t": frame(entries())}
    first = frame_job(tmp_path, table).refresh()["big"]
    assert first.write is not None and first.write.mode == "created"
    for _run in range(2):
        again = frame_job(tmp_path, table).refresh()["big"]
        assert again.started.startswith("resumed from")
        assert again.write is not None and again.write.mode == "skipped"
    assert DeltaTable(str(tmp_path / "big")).transaction_version("sverify:big") == 1
    # A new process whose read differs numbers its version above the record.
    table["t"] = frame([*entries(), {"id": 3, "ts": 30, "amount": 50}])
    w = frame_job(tmp_path, table).refresh()["big"].write
    assert w is not None and w.contract.sources == {"payments": 2}
    assert sink_ids(tmp_path) == [1, 3]


def test_two_processes_numbering_other_contents_alike(tmp_path, monkeypatch):
    """#965 (the TLA+ model's `today-collision`): P and Q start from the
    sink's record of payments@v1 and both number their first read v2, with
    other contents. Q, past `_continue_versions` when P commits, must not
    take P's commit at v2 for its own state."""
    table = {"t": frame(entries())}
    frame_job(tmp_path, table).refresh()
    with_3 = frame([*entries(), {"id": 3, "ts": 30, "amount": 50}])
    with_4 = frame([*entries(), {"id": 4, "ts": 40, "amount": 60}])
    table["t"] = with_4
    q = frame_job(tmp_path, table)
    original = DeltaSink._stored

    def p_commits(self):
        out = original(self)
        if self is q.sink:
            monkeypatch.setattr(DeltaSink, "_stored", original)
            table["t"] = with_3
            frame_job(tmp_path, table).refresh()
            assert sink_ids(tmp_path) == [1, 3]
            table["t"] = with_4
        return out

    monkeypatch.setattr(DeltaSink, "_stored", p_commits)
    w = q.refresh()["big"].write
    assert w is not None and w.mode != "skipped" and w.contract.sources == {"payments": 3}
    assert sink_ids(tmp_path) == [1, 4]
    # Q writes on from its own state.
    table["t"] = frame(
        [*entries(), {"id": 4, "ts": 40, "amount": 60}, {"id": 5, "ts": 50, "amount": 70}]
    )
    q.refresh()
    assert sink_ids(tmp_path) == [1, 4, 5]


def test_a_new_process_resumes_a_static_source_from_its_sink(tmp_path):
    """The digests of the view's static tables are compared table by table:
    the pipeline does not hold the view while it is being built."""

    def job():
        return big(payments_source()).write(DeltaSink(str(tmp_path / "big")))

    job().refresh()
    again = job().refresh()["big"]
    assert again.started.startswith("resumed from")
    assert again.write is not None and again.write.mode == "skipped"


def test_the_content_digest_hashes_every_column_whatever_their_names():
    """#3753: a column named like the table the digest registers is not taken
    for the whole row."""
    from sverify.incremental import content_digest

    for name in ("t", "u", "__sverify_digest"):
        a, b = (pa.table({name: [1], "value": [v]}) for v in (10, 20))
        assert content_digest(a) != content_digest(b)
        assert content_digest(a) == content_digest(pa.table({name: [1], "value": [10]}))


L, S = pa.list_(pa.int64()), pa.struct([("a", pa.int64())])
NESTED = [
    (L, [None, [], [None], [None, None], [1], [1, None]]),
    (pa.list_(L), [None, [], [None], [[]], [[None]], [[1], [2]], [[1, 2]], [[1, 2], []]]),
    (pa.list_(pa.string()), [None, [], [None], [""], ["NULL"], ["a, b"], ["a", "b"]]),
    (pa.list_(pa.binary()), [[None, b"NULL"], [b"NULL", None], [b"a, NULL"], [b"a", None]]),
    (S, [None, {"a": None}, {"a": 1}]),
    (pa.struct([("s", S)]), [None, {"s": None}, {"s": {"a": None}}]),
    (pa.map_(pa.string(), L), [None, [], [("k", None)], [("k", [])]]),
    (pa.list_(pa.int64(), 1), [None, [None], [1]]),
]


@pytest.mark.parametrize(("kind", "values"), NESTED, ids=[str(t) for t, _values in NESTED])
def test_the_content_digest_tells_nested_values_apart(kind, values):
    """DuckDB hashes a NULL list like an empty one, and a NULL struct like one
    of NULLs, so other contents read as the ones recorded (#6086)."""
    from sverify.incremental import content_digest

    assert len({content_digest(pa.table({"x": pa.array([v], kind)})) for v in values}) == len(
        values
    )


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_restart_sees_an_empty_list_become_null(tmp_path, engine):
    schema = pa.schema([("id", pa.int64()), ("a", L)])

    @sv.transform()
    def missing(t):
        return t.select("id", none=t.a.isnull())

    class Api(Source):
        def __init__(self, a: Any):
            super().__init__("t", assumes="the server's table", schema=schema)
            self.a = a

        def read(self, since: Any) -> Batch | None:
            rows = pa.Table.from_pylist([{"id": 1, "a": self.a}, {"id": 2, "a": [5]}], schema)
            return Batch(table=rows, cursor=1) if since is None else None

    for a in ([], None, []):
        node = Api(a).pipe(missing)
        node.write(DeltaSink(str(tmp_path / "out"))).refresh(engine=engine)
        found = DeltaTable(str(tmp_path / "out")).to_pyarrow_table().to_pylist()
        assert {r["id"]: r["none"] for r in found} == {1: a is None, 2: False}


def test_the_content_digest_is_the_one_sinks_have_recorded(monkeypatch):
    """A sink's record holds the digest, so another value reads as other
    contents: these are 0.12's on DuckDB 2.0.1, but for the table with a list,
    whose digest changed once (#6086). No engine need be the default,
    and the running one doesn't matter: nodes on several share a source."""
    import datetime as dt
    from decimal import Decimal

    import duckdb

    from sverify._store import running_on
    from sverify.incremental import content_digest

    if duckdb.__version__ != "2.0.1":
        pytest.skip("another DuckDB may hash otherwise")
    monkeypatch.delenv("SVERIFY_ENGINE", raising=False)
    mixed = pa.table(
        {
            "s": ["a", None],
            "d": pa.array([Decimal("1.50"), None], pa.decimal128(10, 2)),
            "l": [[1, 2], None],
            "t": pa.array(
                [dt.datetime(2026, 1, 1, 2, tzinfo=dt.UTC), None], pa.timestamp("us", "UTC")
            ),
        }
    )
    recorded = {
        "a2a0fdd7139d7a99ce4311b6e4d31af2f0492af75b20ae4cebaee89bec800ac8": pa.table(
            {"id": [1, 2, 2, None]}
        ),
        "a375d07789ec5aefd677b547db726548e6aa3d13c3c361a60000e5fc4a3147f4": pa.table(
            {"x": [0.0, -0.0, float("nan"), None]}
        ),
        "9375577a1a00f3f27491e773246bfaf66acf378a7572d38e991146a85386f8d8": mixed,
        "4a9bbc94860d1a4ce992b6480b5c1dbb2dd15b3c4951abf61c8865eca0087035": pa.table(
            {"id": pa.array([], pa.int64())}
        ),
        "1fa0d98b76b44a0f045e04a0a1370d3c3292a62bc33f0828e6e6221c1668cc62": pa.table({}),
    }
    for digest, t in recorded.items():
        assert content_digest(t) == digest
        with running_on("snowflake"):
            assert content_digest(t) == digest


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="the system sets no zone by variable")
def test_a_sources_condition_reads_utc_whatever_the_hosts_time_zone(monkeypatch):
    """`filter_rows` runs on a connection of its own with the time zone UTC, on any host:
    both rows are on or after midnight UTC, though one lies before it in New York
    (#5677, ruling 581)."""
    import datetime as dt

    from sverify.io._common import filter_rows

    ts = [dt.datetime(2026, 1, 1, h, tzinfo=dt.UTC) for h in (2, 6)]
    t = pa.table({"ts": pa.array(ts, pa.timestamp("us", "UTC"))})
    try:
        with monkeypatch.context() as m:
            m.setenv("TZ", "America/New_York")
            time.tzset()
            assert filter_rows(t, "ts >= '2026-01-01'").column("ts").to_pylist() == ts
    finally:
        time.tzset()


def test_a_process_behind_another_never_writes_a_lower_epoch(tmp_path):
    """Q reads payments@v2 by its own count while P, another process, has
    written the sink at v4 with other contents. A source that cannot restore
    numbers its reads per process, so Q's lower version says nothing of which
    contents are newer: Q numbers its read above P's and replaces the rows at
    a higher epoch, never a lower one (#4322)."""
    table = {"t": frame(entries())}
    q = frame_job(tmp_path, table)
    q.refresh()
    theirs = {"t": frame(entries())}
    p = frame_job(tmp_path, theirs)
    for i in (3, 4, 5):
        theirs["t"] = frame([*entries(), {"id": i, "ts": 10 * i, "amount": 50}])
        p.refresh()
    epoch = p.sink.contract().epoch
    table["t"] = frame([*entries(), {"id": 9, "ts": 90, "amount": 60}])
    w = q.refresh()["big"].write
    assert w is not None and w.contract.epoch > epoch
    assert q.sink.contract().epoch > epoch
    assert sink_ids(tmp_path) == [1, 9]


def test_a_skip_on_the_same_contents_takes_the_records_higher_version(tmp_path):
    """Q reads contents A at v1 by its own count. P, another process, goes A,
    B, A and records A at v3. Q's refresh skips, since the sink holds its
    state, and takes the record's version, as the model's skip does (ruling
    470, #4322); its next change is numbered above it and written on."""
    table = {"t": frame(entries())}
    q = frame_job(tmp_path, table)
    q.refresh()
    theirs = {"t": frame([*entries(), {"id": 3, "ts": 30, "amount": 50}])}
    p = frame_job(tmp_path, theirs)
    p.refresh()
    theirs["t"] = frame(entries())
    p.refresh()
    assert p.sink.contract().sources == {"payments": 3}
    w = q.refresh()["big"].write
    assert w is not None and w.mode == "skipped" and w.contract.sources == {"payments": 3}
    table["t"] = frame([*entries(), {"id": 4, "ts": 40, "amount": 60}])
    w = q.refresh()["big"].write
    assert w is not None and w.contract.sources == {"payments": 4}
    assert sink_ids(tmp_path) == [1, 4]


def test_contents_that_come_back_are_written_as_they_are(tmp_path):
    """A frame's contents go A, B, A, and the digest repeats: each refresh
    leaves the sink with the plan over the current contents, written as a
    change on the last commit, and a new process with contents A resumes
    (ruling 470, #4322)."""
    a = frame(entries())
    b = frame([*entries(), {"id": 3, "ts": 30, "amount": 50}])
    table = {"t": a}
    node = frame_job(tmp_path, table)
    for contents, ids in ((a, [1]), (b, [1, 3]), (a, [1]), (b, [1, 3]), (a, [1])):
        table["t"] = contents
        node.refresh()
        assert sink_ids(tmp_path) == ids
    again = frame_job(tmp_path, {"t": a}).refresh()["big"]
    assert again.write is not None and again.write.mode == "skipped"
    assert sink_ids(tmp_path) == [1]


def test_a_skip_on_the_same_contents_keeps_a_higher_own_version(tmp_path):
    """Q's source has counted five reads, through a second node, while P,
    another process, recorded the same contents at v1. Q's node skips and
    keeps v5: the source's change log is numbered for every reader, so its
    version never goes down, and the second node still gets its changes
    (ruling 470 B, #4322)."""
    a = frame(entries())
    b = frame([*entries(), {"id": 3, "ts": 30, "amount": 50}])
    frame_job(tmp_path, {"t": a}).refresh()
    table = {"t": a}
    src = from_frame(lambda: table["t"], name="payments")
    node = big(src).write(DeltaSink(str(tmp_path / "big")))
    other = big(src).write(DeltaSink(str(tmp_path / "other")))
    for contents in (b, a, b, a):
        table["t"] = contents
        other.refresh()
    w = node.refresh().writes[0]
    assert w.mode == "skipped"
    assert w.contract.sources["payments"] > 1
    table["t"] = b
    assert other.refresh().writes[0].contract.sources["payments"] > w.contract.sources["payments"]
    ids = sorted(
        r["id"] for r in DeltaTable(str(tmp_path / "other")).to_pyarrow_table().to_pylist()
    )
    assert ids == [1, 3]
    assert node.refresh().writes[0].mode != "skipped"
    assert sink_ids(tmp_path) == [1, 3]


def test_two_processes_skip_on_each_others_records_and_resume(tmp_path):
    """P and Q write the same contents in turn and skip on each other's
    records; a new process of each then resumes and writes nothing (ruling
    470, #4322)."""
    a = frame(entries())
    p = frame_job(tmp_path, {"t": a})
    q = frame_job(tmp_path, {"t": a})
    p.refresh()
    assert q.refresh()["big"].write.mode == "skipped"
    assert p.refresh()["big"].write.mode == "skipped"
    for _round in range(2):
        again = frame_job(tmp_path, {"t": a}).refresh()["big"]
        assert again.started.startswith("resumed from")
        assert again.write is not None and again.write.mode == "skipped"


def test_an_empty_read_after_a_stale_cursor_does_not_resume_the_old_sink(tmp_path):
    """#4320 (H5, I5, K12): the cursor no longer restores and the source is
    now empty. The first read must not take the sink's version, or the node
    resumes over rows the source no longer has. The sink has the only copy of
    them, so it stays as it is (ruling 573)."""
    log = entries()

    def job():
        schema = pa.schema([("id", pa.int64()), ("ts", pa.int64()), ("amount", pa.int64())])
        return big(Log(log, schema=schema)).write(DeltaSink(str(tmp_path / "big")))

    job().refresh()
    del log[:]  # the log was truncated to nothing: cursor 2 is gone
    before = DeltaTable(str(tmp_path / "big")).to_pyarrow_table()
    assert before.num_rows > 0
    for _again in range(2):
        with pytest.raises(SinkKept, match="no longer returns rows that they came from"):
            job().refresh()
    assert DeltaTable(str(tmp_path / "big")).to_pyarrow_table() == before


@pytest.mark.parametrize("kind", ["append", "snapshot"])
def test_a_batch_that_is_not_changes_refuses_deletes(kind):
    """#4271: only a batch of kind "changes" applies deletes; another kind
    refuses them rather than drop them while the cursor moves past."""
    with pytest.raises(ValueError, match=f'kind "{kind}" carries no deletes'):
        Batch(table=pa.table({"id": [2]}), deletes=pa.table({"id": [1]}), cursor=2, kind=kind)
    with pytest.raises(ValueError, match="unknown batch kind 'upsert'"):
        Batch(table=pa.table({"id": [2]}), kind="upsert")  # type: ignore[arg-type]


def test_a_sink_with_the_old_committed_hook_is_refused():
    """#4271: nothing calls `committed()` since it became `contract()`; a sink
    that still defines it would write each state again after a restart."""
    with pytest.raises(TypeError, match=r"defines committed\(\).*override contract"):

        class Old(Sink):
            def committed(self):
                return None

            def write(self, change):
                pass

    class Both(Sink):  # one that overrides contract too is fine
        def committed(self):
            return None

        def contract(self, version=None):
            return None


def test_sink_from_is_not_called_for_a_change_the_node_filters_out():
    orders, got = [(1, 15)], []

    def table(rows):
        return pa.table(
            {"id": [r[0] for r in rows], "amount": [r[1] for r in rows]},
            schema=pa.schema([("id", pa.int64()), ("amount", pa.int64())]),
        )

    src = from_frame(lambda: table(orders), name="orders")
    node = src.pipe(lambda t: t.filter(t.amount > 10)).write(
        sink_from(lambda t: got.append(t.num_rows), name="big")
    )
    node.refresh()
    orders.append((2, 3))
    write = node.refresh().writes[0]
    assert got == [1]
    assert (write.mode, write.inserts, write.deletes) == ("update", 0, 0)
    orders.append((3, 20))
    node.refresh()
    assert got == [1, 2]
