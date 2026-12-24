"""Another writer's commits on a node's Delta table: those that change no rows
leave the node's record standing, by what they did and not by their name
(#5516, ruling 541)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.io import DeltaSink, DeltaSource, from_query

pytest.importorskip("deltalake")
from deltalake import DeltaTable, Field, TableFeatures, write_deltalake  # noqa: E402
from deltalake.exceptions import DeltaError  # noqa: E402
from deltalake.schema import PrimitiveType  # noqa: E402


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


class Job:
    """A node over a source that forgets. Its table has two files."""

    def __init__(self, tmp: Path, engine: str = "duckdb") -> None:
        self.path, self.engine, self.held = tmp / "out", engine, list(range(1, 6))
        node = self.start()
        node.refresh(engine=engine)
        self.held += range(6, 11)
        node.refresh(engine=engine)

    def start(self) -> Any:
        def read(since: int | None) -> pa.Table:
            return ids(*(a for a in self.held if a > (since or 0)))

        node = from_query(read, cursor_on="a", name="t").pipe(sv.transform()(lambda t: t))
        return node.write(DeltaSink(str(self.path)))

    def restart(self) -> Any:
        """After the source has dropped five rows and gained one."""
        self.held = list(range(6, 12))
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
    same = Counter(map(str, job.table().to_pyarrow_table().to_pylist())) == before
    assert job.stands() == same == (operation in SAME)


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

    def refresh(self, *columns: str) -> None:
        source = from_query(lambda since: self.rows(since or 0), cursor_on="a", name="t")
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
    """The names, their order and the types stay, and the values don't. delta-rs
    can't replace the rows of such a table, so it stays as it is."""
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
        job.refresh("a", "b")
    assert job.state() == before
    job.held.append(4)
    job.refresh("a", "b", "c")  # the old query goes on
    assert job.state()[1] == job.rows().to_pydict()
