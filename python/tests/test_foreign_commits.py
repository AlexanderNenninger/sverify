"""Another writer's commits on a node's Delta table: those that change no rows
leave the node's record standing, by what they did and not by their name
(#5516, ruling 541)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.io import Batch, DeltaSink, DeltaSource, Source, from_query
from sverify.nodes import SinkKept

pytest.importorskip("deltalake")
from deltalake import (  # noqa: E402
    CommitProperties,
    DeltaTable,
    Field,
    TableFeatures,
    write_deltalake,
)
from deltalake.exceptions import DeltaError  # noqa: E402
from deltalake.schema import PrimitiveType  # noqa: E402

from sverify.io.delta import METADATA_KEY  # noqa: E402


def ids(*a: int) -> pa.Table:
    return pa.table({"a": pa.array(a, pa.int64())})


def constrained(t: DeltaTable) -> None:
    t.alter.add_constraint({"p": "a > 0"})


def vacuumed(t: DeltaTable) -> None:
    t.optimize.compact()
    t.vacuum(0, dry_run=False, enforce_retention_duration=False)


def merged(t: DeltaTable) -> None:
    merge = t.merge(ids(1, 99), "t.a = s.a", source_alias="s", target_alias="t")
    merge.when_not_matched_insert_all().execute()


OPERATIONS: dict[str, Any] = {
    "ADD FEATURE": lambda t: t.alter.add_feature(
        [TableFeatures.AppendOnly], allow_protocol_versions_increase=True
    ),
    "SET TBLPROPERTIES": lambda t: t.alter.set_table_properties(
        {"delta.logRetentionDuration": "interval 40 days"}
    ),
    "UPDATE TABLE METADATA": lambda t: t.alter.set_table_description("orders"),
    "UPDATE FIELD METADATA": lambda t: t.alter.set_column_metadata("a", {"comment": "the key"}),
    "ADD CONSTRAINT": constrained,
    "DROP CONSTRAINT": lambda t: (constrained(t), t.alter.drop_constraint("p")),
    "OPTIMIZE": lambda t: t.optimize.compact(),
    "VACUUM END": vacuumed,
    "ADD COLUMN": lambda t: t.alter.add_columns(Field("b", PrimitiveType("long"))),
    "WRITE": lambda t: write_deltalake(t, ids(99), mode="append"),
    "DELETE": lambda t: t.delete("a = 3"),
    "UPDATE": lambda t: t.update(updates={"a": "a + 100"}, predicate="a = 3"),
    "MERGE": merged,
    "RESTORE": lambda t: t.restore(1),
}
SAME = list(OPERATIONS)[: list(OPERATIONS).index("ADD COLUMN")]


class Own(Source):
    """The same as `from_query`, written by a user."""

    def __init__(self, rows: Any) -> None:
        super().__init__("t", assumes="a only grows")
        self.rows = rows

    def read(self, since: Any) -> Batch | None:
        new = self.rows(since)
        return Batch(table=new, cursor=max(new["a"].to_pylist(), default=since))

    def restore(self, cursor: Any) -> Any:
        return ids(*(a for a in self.rows(None)["a"].to_pylist() if a <= cursor))


def by_query(rows: Any) -> Any:
    return from_query(rows, cursor_on="a", name="t")


def same(t: Any) -> Any:
    return t.select("a")


def counts(t: Any) -> Any:
    return t.group_by(a=t.a % 2).aggregate(n=t.count())


class Job:
    """A node over a source that forgets. Its table has two files."""

    def __init__(
        self,
        tmp: Path,
        engine: str = "duckdb",
        source: Any = by_query,
        query: Any = same,
        requires: Any = None,
    ) -> None:
        self.path, self.engine, self.held = tmp / "out", engine, list(range(1, 6))
        self.source, self.query, self.requires = source, query, requires
        node = self.start()
        node.refresh(engine=engine)
        self.held += range(6, 11)
        node.refresh(engine=engine)

    def start(self) -> Any:
        def read(since: int | None) -> pa.Table:
            return ids(*(a for a in self.held if a > (since or 0)))

        node = self.source(read).pipe(sv.transform(requires=self.requires)(self.query))
        return node.write(DeltaSink(str(self.path)))

    def restart(self, purge: bool = True) -> Any:
        """After the source has gained a row and, with `purge`, dropped five."""
        self.held = list(range(6 if purge else 1, 12))
        return self.start().refresh(engine=self.engine)

    def table(self) -> DeltaTable:
        return DeltaTable(str(self.path))

    def rows(self) -> list[int]:
        return sorted(self.table().to_pyarrow_table()["a"].to_pylist())

    def commit(self, *actions: dict[str, Any], operation: str = "Something new") -> None:
        """A commit by hand, as deltalake can't write Spark's."""
        info = {"commitInfo": {"timestamp": 0, "operation": operation, "operationParameters": {}}}
        entry = self.path / "_delta_log" / f"{self.table().version() + 1:020d}.json"
        entry.write_text("\n".join(json.dumps(a) for a in (info, *actions)) + "\n")

    def stands(self) -> bool:
        return DeltaSource(str(self.path)).stored() is not None


@pytest.mark.parametrize("operation", OPERATIONS)
def test_the_reading_agrees_with_the_rows(tmp_path: Path, operation: str) -> None:
    job = Job(tmp_path)
    before = Counter(map(str, job.table().to_pyarrow_table().to_pylist()))
    OPERATIONS[operation](job.table())
    assert next(iter(job.table().history(1)))["operation"] == operation
    unchanged = Counter(map(str, job.table().to_pyarrow_table().to_pylist())) == before
    assert job.stands() == unchanged == (operation in SAME)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("operation", ["UPDATE TABLE METADATA", "UPDATE FIELD METADATA"])
def test_a_node_goes_on_after_a_comment(tmp_path: Path, engine: str, operation: str) -> None:
    job = Job(tmp_path, engine)
    OPERATIONS[operation](job.table())
    assert str(job.restart().nodes[0].started).startswith("resumed")
    assert job.rows() == list(range(1, 12))


def test_the_actions_of_sparks_operations(tmp_path: Path) -> None:
    """Derived from Delta Spark's DeltaOperations.scala and PROTOCOL.md, not
    written by Spark: a feature dropped, statistics computed, a file marked
    for clustering."""
    job = Job(tmp_path)
    log = job.path / "_delta_log"
    adds = [json.loads(x) for f in sorted(log.glob("*.json")) for x in f.read_text().splitlines()]
    add = [a["add"] for a in adds if "add" in a][-1]
    job.commit({"txn": {"appId": "spark", "version": 1}}, operation="Empty Commit")
    job.commit({"add": {**add, "dataChange": False}}, operation="COMPUTE STATS")
    assert job.stands()


@pytest.mark.parametrize(
    "action",
    [{"add": {"path": "x"}}, {"cdc": {"dataChange": True}}, {"someNewKind": {}}],
    ids=["an add that doesn't say", "a change", "an unknown kind"],
)
def test_what_a_commit_does_not_say_counts_as_a_change(
    tmp_path: Path, action: dict[str, Any]
) -> None:
    from sverify.io.delta import _changed_since

    table = Job(tmp_path).table()
    commits = [{"version": 9, "actions": [{"commitInfo": {}}, action]}]
    assert _changed_since(table, 1, commits, lambda v: table) is not None


@pytest.mark.parametrize("operation", ["UPDATE TABLE METADATA", "WRITE", "DELETE"])
@pytest.mark.parametrize("later", [None, "SET TBLPROPERTIES"])
def test_a_commit_without_a_commit_info(tmp_path: Path, operation: str, later: Any) -> None:
    """The protocol makes it optional, and delta-rs's `history` skips it."""
    job = Job(tmp_path)
    OPERATIONS[operation](job.table())
    entry = job.path / "_delta_log" / f"{job.table().version():020d}.json"
    lines = [x for x in entry.read_text().splitlines() if "commitInfo" not in x]
    entry.write_text("\n".join(lines) + "\n")
    if later is not None:
        OPERATIONS[later](job.table())
    assert job.stands() == (operation in SAME)
    assert DeltaSource(str(job.path)).contract() is not None


class Mapped:
    """A node whose table gets a column mapping by name, as Databricks and Spark
    write one; deltalake can't, so the commits are made by hand."""

    def __init__(self, path: Path, engine: str) -> None:
        self.path, self.engine, self.held = path, engine, [1, 2, 3]
        self.refresh("a", "b", "c")

    def rows(self, since: int = 0) -> pa.Table:
        a = [x for x in self.held if x > since]
        columns = {"a": a, "b": [x * 10 for x in a], "c": [x * 100 for x in a]}
        return pa.table({n: pa.array(v, pa.int64()) for n, v in columns.items()})

    def refresh(self, *columns: str, keeps: bool = False) -> None:
        """With `keeps`, the source vouches for its rows, so a changed query goes on."""
        source: Any = from_query(lambda since: self.rows(since or 0), cursor_on="a", name="t")
        source._forgets = not keeps
        node = source.pipe(sv.transform()(lambda t: t.select(*columns)))
        node.write(DeltaSink(str(self.path))).refresh(engine=self.engine)

    def metadata(self, change: Any = None, partitions: tuple[str, ...] = ()) -> None:
        log = self.path / "_delta_log"
        entries = [f.read_text().splitlines() for f in sorted(log.glob("*.json"))]
        last = [json.loads(x)["metaData"] for e in entries for x in e if "metaData" in x][-1]
        schema = json.loads(last["schemaString"])
        for i, f in enumerate(schema["fields"]):
            f["metadata"].setdefault("delta.columnMapping.id", i + 1)
            f["metadata"].setdefault("delta.columnMapping.physicalName", f["name"])
        if change is not None:
            schema["fields"] = change(*schema["fields"])
        mode = {"delta.columnMapping.mode": "name", "delta.columnMapping.maxColumnId": "9"}
        last |= {
            "schemaString": json.dumps(schema),
            "partitionColumns": list(partitions),
            "configuration": {**last["configuration"], **mode},
        }
        protocol = {"minReaderVersion": 2, "minWriterVersion": 5}
        entry = log / f"{len(entries):020d}.json"
        actions = [{"protocol": protocol}, {"metaData": last}]
        entry.write_text("\n".join(map(json.dumps, actions)) + "\n")

    def state(self) -> tuple[int, dict[str, Any]]:
        from sverify.io.delta import _read

        table = DeltaTable(str(self.path))
        return table.version(), _read(table).sort_by("a").to_pydict()


def readded(a: Any, b: Any, c: Any) -> list[Any]:
    new = {"delta.columnMapping.id": 7, "delta.columnMapping.physicalName": "col-new"}
    return [a, {**b, "metadata": new}, c]


def swapped(a: Any, b: Any, c: Any) -> list[Any]:
    return [a, {**c, "name": "b"}, {**b, "name": "c"}]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_mapping_switched_on_changes_nothing(tmp_path: Path, engine: str) -> None:
    job = Mapped(tmp_path / "out", engine)
    job.metadata()
    job.held.append(4)
    job.refresh("a", "b", "c")
    assert job.state()[1] == job.rows().to_pydict()


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("change", [readded, swapped], ids=lambda f: f.__name__)
def test_a_column_with_other_values_is_a_change(tmp_path: Path, engine: str, change: Any) -> None:
    """The names, their order and the types stay, and the values don't. sverify
    refuses to replace the rows of such a table, so it stays as it is."""
    job = Mapped(tmp_path / "out", engine)
    job.metadata()
    job.metadata(change)
    assert DeltaSource(str(job.path)).stored() is None
    before = job.state()
    assert before[1] != job.rows().to_pydict()
    job.held.append(4)
    with pytest.raises(DeltaError, match="column-mapped"):
        job.refresh("a", "b", "c")
    assert job.state() == before


def test_another_partition_column_is_a_change(tmp_path: Path) -> None:
    job = Mapped(tmp_path / "out", "duckdb")
    job.metadata(partitions=("b",))
    assert DeltaSource(str(job.path)).stored() is None


@pytest.mark.parametrize("engine", PROFILED)
def test_a_changed_query_leaves_a_mapped_table_whole(tmp_path: Path, engine: str) -> None:
    """#5526: 0.12.0 left it unreadable."""
    job = Mapped(tmp_path / "out", engine)
    job.metadata()
    before = job.state()
    with pytest.raises(DeltaError, match="column-mapped"):
        job.refresh("a", "b", keeps=True)
    assert job.state() == before
    job.held.append(4)
    job.refresh("a", "b", "c")  # the old query goes on
    assert job.state()[1] == job.rows().to_pydict()


SOURCES = pytest.mark.parametrize("source", [by_query, Own])
CHANGES = pytest.mark.parametrize("operation", ["WRITE", "DELETE", "ADD COLUMN"])


@SOURCES
@CHANGES
@pytest.mark.parametrize("engine", PROFILED)
def test_a_real_change_over_a_purged_source_stops(
    tmp_path: Path, engine: str, source: Any, operation: str
) -> None:
    """The table may have the only copy of rows 1 to 5."""
    job = Job(tmp_path, engine, source)
    OPERATIONS[operation](job.table())
    before, version = job.rows(), job.table().version()
    for _ in range(2):
        with pytest.raises(SinkKept, match="in the sink .* after sverify's last commit") as e:
            job.restart()
        assert f"v{version}, {operation}" in str(e.value)
        assert e.value.rows is not None and e.value.rows.num_rows > 0
        assert (job.rows(), job.table().version()) == (before, version)


@SOURCES
@CHANGES
def test_a_real_change_over_a_whole_source_is_computed_again(
    tmp_path: Path, source: Any, operation: str
) -> None:
    """The source still gives every row the record held, so nothing is lost but
    the other writer's change."""
    job = Job(tmp_path, source=source)
    OPERATIONS[operation](job.table())
    job.restart(purge=False)
    assert job.rows() == list(range(1, 12))
    assert job.table().to_pyarrow_table().column_names == ["a"]


def test_the_walk_reads_blank_lines_and_a_version_to_come(tmp_path: Path) -> None:
    job = Job(tmp_path)
    OPERATIONS["UPDATE TABLE METADATA"](job.table())
    entry = job.path / "_delta_log" / f"{job.table().version():020d}.json"
    entry.write_text(entry.read_text().replace("\n", "\n\n"))
    source = DeltaSource(str(job.path))
    assert job.stands()
    assert source.contract(99) == source.contract() is not None
    assert source.contract(0) is None  # the table's creation


def test_a_change_without_a_commit_info_stops_too(tmp_path: Path) -> None:
    job = Job(tmp_path)
    OPERATIONS["WRITE"](job.table())
    version = job.table().version()
    entry = job.path / "_delta_log" / f"{version:020d}.json"
    lines = [x for x in entry.read_text().splitlines() if "commitInfo" not in x]
    entry.write_text("\n".join(lines) + "\n")
    with pytest.raises(SinkKept, match=rf"the newest: v{version}\)"):
        job.restart()
    assert job.rows() == [*range(1, 11), 99]


def test_newer_data_in_a_group_stops_nothing(tmp_path: Path) -> None:
    """Row 11 changes a count, so the old one isn't in the result."""
    job = Job(tmp_path, query=counts)
    write_deltalake(job.table(), pa.table({"a": [7], "n": [1]}), mode="append")
    job.restart(purge=False)
    held = {r["a"]: r["n"] for r in job.table().to_pyarrow_table().to_pylist()}
    assert held == {0: 5, 1: 6}


def test_a_group_that_lost_rows_stops(tmp_path: Path) -> None:
    job = Job(tmp_path, query=counts)
    write_deltalake(job.table(), pa.table({"a": [7], "n": [1]}), mode="append")
    with pytest.raises(SinkKept):
        job.restart()


def test_without_the_recorded_version_what_is_there_decides(tmp_path: Path) -> None:
    """A vacuum took the files of the record's version."""
    job = Job(tmp_path)
    job.table().delete("a = 3")
    job.table().vacuum(0, dry_run=False, enforce_retention_duration=False)
    with pytest.raises(SinkKept, match="5 row|4 row"):
        job.restart()
    job.restart(purge=False)
    assert job.rows() == list(range(1, 12))


def test_a_source_with_history_is_computed_again(tmp_path: Path) -> None:
    source, out = str(tmp_path / "in"), str(tmp_path / "out")
    write_deltalake(source, ids(1, 2))

    def refresh() -> None:
        node = DeltaSource(source, name="t").pipe(sv.transform()(same))
        node.write(DeltaSink(out)).refresh(engine="duckdb")

    refresh()
    write_deltalake(out, ids(99), mode="append")
    DeltaTable(source).delete("a = 1")
    refresh()
    assert DeltaTable(out).to_pyarrow_table()["a"].to_pylist() == [2]


@pytest.mark.parametrize("purge", [True, False])
def test_an_iceberg_sink_too(tmp_path: Path, purge: bool) -> None:
    pytest.importorskip("pyiceberg")
    pytest.importorskip("sqlalchemy")
    from pyiceberg.catalog.sql import SqlCatalog

    from sverify.io import IcebergSink

    (tmp_path / "w").mkdir()
    place = {"uri": f"sqlite:///{tmp_path}/c.db", "warehouse": f"file://{tmp_path}/w"}
    catalog = SqlCatalog("c", **place)
    catalog.create_namespace("n")
    held = list(range(1, 11))

    def refresh() -> None:
        source = by_query(lambda since: ids(*(a for a in held if a > (since or 0))))
        node = source.pipe(sv.transform()(same)).write(IcebergSink(catalog, "n.out"))
        node.refresh(engine="duckdb")

    refresh()
    catalog.load_table("n.out").append(ids(99))
    held[: 5 if purge else 0] = []
    held.append(11)
    if purge:
        with pytest.raises(SinkKept, match="append"):
            refresh()
    else:
        refresh()
    rows = sorted(catalog.load_table("n.out").scan().to_arrow()["a"].to_pylist())
    assert rows == ([*range(1, 11), 99] if purge else list(range(1, 12)))


def before_5721(monkeypatch: pytest.MonkeyPatch, tmp: Path) -> Job:
    """A stored Ibis `range` frame as 0.12.1 wrote it: without the guard of its bounds."""
    from sverify import _meta
    from sverify.ibis_substrait import relations

    def last(t: Any) -> Any:
        w = ibis.range_window(order_by="a", preceding=1, following=0)
        return t.select("a", n=t.count().over(w))

    with monkeypatch.context() as m:
        m.setattr(relations, "frame_guard", lambda *_: None)
        m.setattr(_meta, "VERSION", "0.12.1")
        return Job(tmp, query=last, requires={"t": [ibis._.a.between(0, 1000)]})


def test_a_range_frame_of_an_earlier_release_is_computed_again_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The guard of #5721 changes the plan. The source still gives every row."""
    job = before_5721(monkeypatch, tmp_path)
    [entry] = job.restart(purge=False).nodes
    assert entry.started.startswith("computed: the plan changed"), entry.started
    assert job.rows() == list(range(1, 12))
    [entry] = job.start().refresh(engine=job.engine).nodes
    assert entry.started.startswith("resumed from"), entry.started


def test_a_range_frame_of_an_earlier_release_stops_over_a_purged_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The change is sverify's own, so the only copy of rows 1 to 5 stays (ruling 566 B)."""
    job = before_5721(monkeypatch, tmp_path)
    before = job.table().version()
    with pytest.raises(SinkKept):
        job.restart()
    assert (job.rows(), job.table().version()) == (list(range(1, 11)), before)


def older_maintain(job: Job, cut: bool = False) -> None:
    """The compaction and vacuum of a 0.12.1 `maintain` that read the first
    refresh's record, on top of the second refresh (#5766). With `cut`, the log
    has dropped the two refreshes' commits."""
    record = DeltaSource(str(job.path)).contract(1)
    assert record is not None and record.epoch == 1
    commit = CommitProperties(custom_metadata={METADATA_KEY: record.to_json()})
    wrote = job.table().version()
    job.table().optimize.compact(commit_properties=commit)
    job.table().vacuum(0, dry_run=False, enforce_retention_duration=False, commit_properties=commit)
    assert job.rows() == list(range(1, 11))
    if cut:
        job.table().create_checkpoint()
        for version in range(wrote + 1):
            (job.path / "_delta_log" / f"{version:020d}.json").unlink()


@SOURCES
@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("again", [False, True], ids=["", "maintained again"])
def test_an_outdated_record_gives_way_to_the_rows_own(
    tmp_path: Path, engine: str, source: Any, again: bool
) -> None:
    """The node goes on from the second refresh, though its source dropped rows."""
    job = Job(tmp_path, engine, source)
    older_maintain(job)
    if again:
        DeltaSink(str(job.path)).maintain()
    record = DeltaSource(str(job.path)).contract()
    assert record is not None and record.epoch == 2
    assert str(job.restart().nodes[0].started).startswith("resumed")
    assert job.rows() == list(range(1, 12))


@SOURCES
@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("again", [False, True], ids=["", "maintained again"])
def test_an_outdated_record_alone_is_no_state_to_resume_from(
    tmp_path: Path, engine: str, source: Any, again: bool
) -> None:
    job = Job(tmp_path, engine, source)
    older_maintain(job, cut=True)
    if again:
        DeltaSink(str(job.path)).maintain()
    version = job.table().version()
    with pytest.raises(SinkKept, match="outdated record"):
        job.restart()  # the table has the only copy of rows 1 to 5
    assert (job.rows(), job.table().version()) == (list(range(1, 11)), version)
    job.restart(purge=False)
    assert job.rows() == list(range(1, 12))


def test_an_older_maintain_s_record_of_the_last_write_stands(tmp_path: Path) -> None:
    """Nobody wrote beside it, and the log has dropped the write."""
    job = Job(tmp_path)
    record = DeltaSource(str(job.path)).contract()
    assert record is not None
    commit = CommitProperties(custom_metadata={METADATA_KEY: record.to_json()})
    job.table().optimize.compact(commit_properties=commit)
    job.table().create_checkpoint()
    for version in range(3):
        (job.path / "_delta_log" / f"{version:020d}.json").unlink()
    DeltaSink(str(job.path)).maintain()
    assert str(job.restart().nodes[0].started).startswith("resumed")
    assert job.rows() == list(range(1, 12))
