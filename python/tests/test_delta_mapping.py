"""A node's Delta table for which another tool has switched on column mapping.
sverify refuses to replace its rows, whatever delta-rs does: up to 1.7.0 it refused
too, and 1.8.0 replaces them. 0.12.0 left the table unreadable (#5526)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import sverify as sv
from _engines import PROFILED
from sverify import _quarantine
from sverify.io import DeltaSink, from_query

pytest.importorskip("deltalake")
from deltalake import DeltaTable, TableFeatures  # noqa: E402
from deltalake.exceptions import DeltaError  # noqa: E402

from sverify.io import delta  # noqa: E402

KNOWN, UNKNOWN = "SET TBLPROPERTIES", "ALTER TABLE"  # whether sverify knows that no row changed


def same(t: Any) -> Any:
    return t.select("a", "b")


QUERIES: dict[str, Any] = {
    "a column more": lambda t: t.select("a", "b", "c"),
    "a column less": lambda t: t.select("a"),
    "another filter": lambda t: t.filter(t.a > 1).select("a", "b"),
}


class Job:
    def __init__(self, path: Path, engine: str) -> None:
        self.path, self.engine, self.held = path, engine, [1, 2, 3]
        self.refresh(same)

    def rows(self, since: int = 0) -> pa.Table:
        a = [x for x in self.held if x > since]
        columns = {"a": a, "b": [x * 10 for x in a], "c": [x * 100 for x in a]}
        return pa.table({n: pa.array(v, pa.int64()) for n, v in columns.items()})

    def refresh(self, query: Any, keeps: bool = False) -> None:
        """In a new process, as every node here is a new one. With `keeps`, the
        source vouches for its rows, so a changed query goes on."""
        source: Any = from_query(lambda since: self.rows(since or 0), cursor_on="a", name="t")
        source._forgets = not keeps
        node = source.pipe(sv.transform()(query)).write(DeltaSink(str(self.path)))
        node.refresh(engine=self.engine)

    def map_columns(self, operation: str, mode: str) -> None:
        """As Databricks and Spark do. deltalake can't, so by hand."""
        log = self.path / "_delta_log"
        entries = [f.read_text().splitlines() for f in sorted(log.glob("*.json"))]
        last = [json.loads(x)["metaData"] for e in entries for x in e if "metaData" in x][-1]
        schema = json.loads(last["schemaString"])
        for i, f in enumerate(schema["fields"]):
            f["metadata"]["delta.columnMapping.id"] = i + 1
            f["metadata"]["delta.columnMapping.physicalName"] = f["name"]
        mapping = {"delta.columnMapping.mode": mode, "delta.columnMapping.maxColumnId": "9"}
        last["schemaString"] = json.dumps(schema)
        last["configuration"] |= mapping
        actions = [
            {"commitInfo": {"timestamp": 0, "operation": operation, "operationParameters": {}}},
            {"protocol": {"minReaderVersion": 2, "minWriterVersion": 5}},
            {"metaData": last},
        ]
        entry = log / f"{len(entries):020d}.json"
        entry.write_text("\n".join(map(json.dumps, actions)) + "\n")

    def state(self) -> tuple[int, dict[str, Any]]:
        from sverify.io.delta import _read

        table = DeltaTable(str(self.path))
        return table.version(), _read(table).sort_by("a").to_pydict()


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("mode", ["name", "id"])
@pytest.mark.parametrize("query", QUERIES)
def test_a_changed_query_is_refused(tmp_path: Path, engine: str, mode: str, query: str) -> None:
    job = Job(tmp_path / "out", engine)
    job.map_columns(KNOWN, mode)
    before = job.state()
    for _ in range(2):
        with pytest.raises(DeltaError, match="column-mapped"):
            job.refresh(QUERIES[query], keeps=True)
        assert job.state() == before
    job.held.append(4)
    job.refresh(same)  # the old query goes on
    assert job.state()[1] == job.rows().select(["a", "b"]).to_pydict()


@pytest.mark.parametrize("engine", PROFILED)
def test_an_operation_that_changes_no_row_resumes_the_node(tmp_path: Path, engine: str) -> None:
    """Another tool maps the columns with an operation sverify has no name for. The
    commit changes no row (#5516), so the node resumes. 0.12.1 starts over and is
    refused by the mapping."""
    job = Job(tmp_path / "out", engine)
    job.map_columns(UNKNOWN, "name")
    job.held.append(4)
    job.refresh(same)
    assert job.state()[1] == job.rows().select(["a", "b"]).to_pydict()


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("mode", ["name", "id"])
def test_a_change_is_written_with_the_mappings_field_ids(
    tmp_path: Path, engine: str, mode: str
) -> None:
    """The mapping's readers find the columns by them: delta-rs writes such a file."""
    job = Job(tmp_path / "out", engine)
    before = set(DeltaTable(str(job.path)).file_uris())
    job.map_columns(KNOWN, mode)
    job.held.append(4)
    job.refresh(same)
    [new] = set(DeltaTable(str(job.path)).file_uris()) - before
    fields = pq.read_schema(new)
    assert [f.metadata[b"PARQUET:field_id"] for f in fields] == [b"1", b"2"]


def test_a_mapped_quarantine_table_stays(tmp_path: Path) -> None:
    sink = DeltaSink(str(tmp_path / "out_quarantine"))
    rows = _quarantine.TABLE_SCHEMA.empty_table()
    sink._write_quarantine(rows, {})
    job = Job.__new__(Job)
    job.path = tmp_path / "out_quarantine"
    job.map_columns(KNOWN, "name")
    version = DeltaTable(str(job.path)).version()
    with pytest.raises(DeltaError, match="column-mapped"):
        sink._write_quarantine(rows, {})
    assert DeltaTable(str(job.path)).version() == version


@pytest.mark.parametrize("engine", PROFILED)
def test_a_table_feature_sverify_has_no_rule_for_is_delta_rss(
    tmp_path: Path, engine: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A later delta-rs may write tables with row tracking, say. It then writes the
    files, as sverify's own have no row ids."""
    job = Job(tmp_path / "out", engine)
    job.held.append(4)
    monkeypatch.setattr(delta, "_NATIVE_WRITES", set())
    DeltaTable(str(job.path)).alter.add_feature(
        TableFeatures.AppendOnly, allow_protocol_versions_increase=True
    )
    job.refresh(same)
    names = [Path(f).name for f in DeltaTable(str(job.path)).file_uris()]
    assert len(names) == 2 and not any(n.endswith("-sverify.parquet") for n in names)
    assert job.state()[1] == job.rows().select(["a", "b"]).to_pydict()
