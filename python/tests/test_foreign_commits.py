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
    [{"add": {}}, {"someNewKind": {"a": 1}}],
    ids=["an add that doesn't say", "an unknown kind"],
)
def test_what_a_commit_does_not_say_counts_as_a_change(
    tmp_path: Path, action: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from sverify.io import delta

    job, read = Job(tmp_path), json.loads
    OPERATIONS["UPDATE TABLE METADATA"](job.table())
    assert job.stands()

    def loads(line: bytes) -> Any:
        return {**read(line), **action} if b"commitInfo" in line else read(line)

    monkeypatch.setattr(delta.json, "loads", loads)
    table = job.table()
    assert delta._changed_since(table, 1, [table.version()], lambda v: table) is not None


def test_a_commit_that_cannot_be_read_counts_as_a_change(tmp_path: Path) -> None:
    from sverify.io import delta

    job = Job(tmp_path)
    table = job.table()
    why = delta._changed_since(table, table.version(), [table.version() + 1], lambda v: table)
    assert why is not None and "can't be read" in why
