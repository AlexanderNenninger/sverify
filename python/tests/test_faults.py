"""The faults of earlier releases that a stored table may have (ruling 563
amendment B): which records they mark, and what clears the mark."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from _repo import ROOT, needs_repo
from sverify import _faults, _plugins
from sverify._pipe import Pipeable
from sverify.io import Contract, DeltaSink, DeltaSource, Snapshot, SourceBatch, StaticSource

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402


def test_a_record_is_affected_below_the_first_fixed_release_of_its_line() -> None:
    fault = _faults.Fault(issue=1, what="x", kinds=("delta",), fixed=("0.12.3", "0.13.0"))
    cases = {
        None: True,  # no writer's release: every fault of its kinds
        "0.11.0": True,  # older than the first line that fixes it
        "0.12.1": True,
        "0.12.3": False,
        "0.13.0": False,
        "0.13.0.dev0": False,
        "0.14.0": False,  # newer than every line
    }
    for writer, want in cases.items():
        assert _faults._has(fault, _faults.release_of(writer)) is want, writer


def test_a_fault_has_a_first_release() -> None:
    fault = _faults.Fault(issue=1, what="x", kinds=("delta",), fixed=("0.13.0",), since="0.12.0")
    assert not _faults._has(fault, (0, 11, 0))
    assert _faults._has(fault, (0, 12, 1))


def test_only_the_kinds_of_a_fault_are_marked() -> None:
    assert [f.label for f in _faults.affected("0.12.1", {"delta"})] == ["#5711"]
    assert [f.label for f in _faults.affected("0.12.1", {"own"})] == ["#5712"]
    assert _faults.affected("0.12.1", {"static", "files", "query"}) == []
    assert _faults.affected("0.13.0", {"delta", "own"}) == []


def test_a_release_that_has_the_fault_marks_nothing() -> None:
    """Only a release that fixes the fault can tell: the next refresh on it will."""
    assert _faults.marks("0.12.1", [], {"delta"}, "0.12.2") == []
    assert _faults.marks("0.12.1", [], {"delta"}, "0.13.0") == ["#5711"]
    assert _faults.marks("0.12.1", ["#9"], {"static"}, "0.13.0") == ["#9"]


def test_the_kinds_come_from_the_class() -> None:
    assert _faults.kinds_of(StaticSource(pa.table({"x": [1]}), name="t")) == {"static"}
    assert _faults.kinds_of(object()) == {"own"}


def test_every_fault_names_known_kinds_and_a_release() -> None:
    for fault in _faults.FAULTS:
        assert set(fault.kinds) <= set(_faults.KINDS)
        assert all(_faults.release_of(r) for r in fault.fixed)
        assert (fault.action == "compute") == (fault.entry is not None)


FORMAT_3 = [
    "node",
    "plan",
    "sources",
    "epoch",
    "not_null",
    "checks",
    "unique",
    "digests",
    "cursors",
    "table_ids",
    "fingerprints",
    "conditions",
    "engine",
    "engine_version",
    "sverify",
    "semantics",
    "package",
    "retention",
    "writes",
    "format",
]


def test_the_record_of_format_3_gains_no_field() -> None:
    """A release that doesn't know a field drops it, and 0.12.1 on Iceberg then
    fails to find its own write by the record's digest (#5773): what a release
    keeps beside the record goes into a table property (`_faults.MARK`)."""
    import dataclasses

    assert [f.name for f in dataclasses.fields(Contract)] == FORMAT_3


def test_the_mark_text_round_trips_and_is_authoritative_for_its_record() -> None:
    text = _faults.mark_text(["#5711"], 7)
    assert _faults.faults_of(text) == ["#5711"]
    kinds = {"delta"}
    # the record the mark was set at: the mark alone, also after an audit cleared it
    assert _faults.carried(text, "0.12.1", 7, kinds, "0.13.0") == ["#5711"]
    assert _faults.carried(_faults.mark_text([], 7), "0.12.1", 7, kinds, "0.13.0") == []
    # a record written since by an affected release: its faults are added again
    assert _faults.carried(_faults.mark_text([], 7), "0.12.1", 8, kinds, "0.13.0") == ["#5711"]
    assert _faults.carried(None, "0.12.1", 8, kinds, "0.13.0") == ["#5711"]
    assert _faults.carried(text, "0.13.0", 8, kinds, "0.13.0") == ["#5711"]  # carried on
    assert _faults.carried("not json", "0.13.0", 8, kinds, "0.13.0") == []


def _mark(path: str) -> list[str]:
    """The faults the table's mark property names."""
    return _faults.faults_of(DeltaTable(path).metadata().configuration.get(_faults.MARK))


@sv.transform()
def copy_(src: Any) -> Any:
    return src.select("x")


def test_a_resume_of_a_record_an_affected_release_wrote_is_marked_until_an_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src, out = str(tmp_path / "t"), str(tmp_path / "out")
    write_deltalake(src, pa.table({"x": [1, 2]}))

    def refresh(**kw: Any) -> str:
        return str(copy_(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh(**kw))

    real = _plugins.runtime

    def written_by_0_12_1(*a: Any, **k: Any) -> dict[str, Any]:
        return {**real(*a, **k), "sverify": "0.12.1"}

    monkeypatch.setattr(_plugins, "runtime", written_by_0_12_1)
    refresh()
    monkeypatch.setattr(_plugins, "runtime", real)
    write_deltalake(src, pa.table({"x": [3]}), mode="append")

    first = refresh()
    assert "#5711" in first and "Nothing was recomputed" in first
    assert _mark(out) == ["#5711"]

    write_deltalake(src, pa.table({"x": [4]}), mode="append")
    assert "Nothing was recomputed" not in refresh()  # told once
    assert _mark(out) == ["#5711"]  # the mark stands

    assert "cleared" in refresh(audit=True)
    write_deltalake(src, pa.table({"x": [5]}), mode="append")
    refresh()
    assert _mark(out) == []
    assert sorted(DeltaTable(out).to_pyarrow_table()["x"].to_pylist()) == [1, 2, 3, 4, 5]


def test_an_older_reader_of_a_newer_record_finds_the_write_by_the_texts_digest() -> None:
    """A release that does not know a field drops it when it parses the
    record (0.12.1 does), and Iceberg names the write by the text's digest."""
    pytest.importorskip("pyiceberg")
    from pyiceberg.table.snapshots import Operation, Summary

    from sverify.io.iceberg import EPOCH, PLAN, WRITE, _digest, _write_of

    text = json.dumps(
        {
            "node": "n", "plan": "p", "sources": {"t": 1}, "epoch": 1, "not_null": [],
            "checks": {}, "unique": [], "unchecked": ["#5711"], "from_the_future": 1,
        },
        sort_keys=True,
    )  # fmt: skip
    older = Contract(
        node="n", plan="p", sources={"t": 1}, epoch=1, not_null=[], checks={}, unique=[]
    )
    summary = Summary(Operation.APPEND, **{PLAN: "p", EPOCH: "1", WRITE: _digest(text)})
    assert _write_of(older, text)(summary) == summary
    assert _write_of(older)(summary) is None  # hashed from what it kept: not the write


@needs_repo
def test_the_upgrading_notes_list_every_fault_of_the_table() -> None:
    notes = (ROOT / "docs" / "upgrading.md").read_text() + "".join(
        p.read_text() for p in (ROOT / "docs" / "upgrading.d").glob("*.md")
    )
    missing = [f.label for f in _faults.FAULTS if f"issues/{f.issue})" not in notes]
    assert not missing, f"the upgrading notes do not list {missing}: add them to a fragment"


def test_a_record_the_audit_cleared_is_written_though_nothing_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mark is in the record, so clearing it writes the record again: the
    next process must not find it back (reviewer A, #5786)."""
    src, out = str(tmp_path / "t"), str(tmp_path / "out")
    write_deltalake(src, pa.table({"x": [1, 2]}))
    real = _plugins.runtime
    with monkeypatch.context() as m:
        m.setattr(_plugins, "runtime", lambda *a, **k: {**real(*a, **k), "sverify": "0.12.1"})
        copy_(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh()
    assert _mark(out) == []

    node = copy_(DeltaSource(src, name="t")).write(DeltaSink(out))
    assert "#5711" in str(node.refresh())  # marked and told
    assert _mark(out) == ["#5711"]
    assert "cleared" in str(node.refresh(audit=True))  # nothing to write but the record
    assert _mark(out) == []

    again = copy_(DeltaSource(src, name="t")).write(DeltaSink(out))
    assert "Nothing was recomputed" not in str(again.refresh())  # not told again


def test_a_job_that_takes_rows_an_older_job_wrote_keeps_their_mark(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A running job skips to the state another job wrote, then writes on top
    of its rows: the record keeps the faults the other release can have."""
    src, out = str(tmp_path / "t"), str(tmp_path / "out")
    write_deltalake(src, pa.table({"x": [1]}))
    a = copy_(DeltaSource(src, name="t")).write(DeltaSink(out))
    a.refresh()

    write_deltalake(src, pa.table({"x": [2]}), mode="append")
    real = _plugins.runtime
    with monkeypatch.context() as m:
        m.setattr(_plugins, "runtime", lambda *a, **k: {**real(*a, **k), "sverify": "0.12.1"})
        copy_(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh()  # the older job
    a.refresh()  # the same state: this job skips to the other's rows
    write_deltalake(src, pa.table({"x": [3]}), mode="append")
    a.refresh()
    assert _mark(out) == ["#5711"]
    assert sorted(DeltaTable(out).to_pyarrow_table()["x"].to_pylist()) == [1, 2, 3]


def test_a_node_computed_again_whole_leaves_no_mark(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src, out = str(tmp_path / "t"), str(tmp_path / "out")
    write_deltalake(src, pa.table({"x": [1, 2]}))
    real = _plugins.runtime
    with monkeypatch.context() as m:
        m.setattr(_plugins, "runtime", lambda *a, **k: {**real(*a, **k), "sverify": "0.12.1"})
        copy_(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh()
    copy_(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh()
    assert _mark(out) == ["#5711"]

    @sv.transform()
    def other(t: Any) -> Any:
        return t.filter(t.x > 0).select("x")  # another plan: the rows are computed again whole

    other(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh()
    assert _mark(out) == []
    assert sorted(DeltaTable(out).to_pyarrow_table()["x"].to_pylist()) == [1, 2]


class _Reordered(Pipeable):
    """A table of the user's own whose v1 lists its columns the other way round."""

    AB = pa.schema([("a", pa.int64()), ("b", pa.int64())])
    BA = pa.schema([("b", pa.int64()), ("a", pa.int64())])

    def __init__(self, version: int) -> None:
        self.name, self.version = "src", version
        self.tables = {
            0: pa.table({"a": [1], "b": [10]}, self.AB),
            1: pa.table({"b": [10, 20], "a": [1, 2]}, self.BA),
        }

    def schema(self) -> pa.Schema:
        return self.tables[self.version].schema

    def latest(self) -> int:
        return self.version

    def snapshot(self, version: int | None = None) -> Snapshot:
        v = self.version if version is None else version
        return Snapshot(version=v, table=self.tables[v], facts=[])

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        end = self.version if until is None else until
        if since == end:
            return SourceBatch.unchanged(since)
        return SourceBatch.from_changes(
            since, end, assumes="own", schema=self.tables[end].schema, inserts=[(20, 2)]
        )


@sv.transform()
def _keep_ab(src: Any) -> Any:
    return src.select("a", "b")


def test_a_restart_after_the_columns_were_reordered_computes_the_node_again(
    tmp_path: Path,
) -> None:
    """Why #5712 is no row of `FAULTS`: a node that read a source's columns in
    one order never resumes the rows of a plan read in another, since the
    plan's digest lists them. A change of what moves the digest must keep this
    (ruling 563, 566)."""
    out = str(tmp_path / "out")
    before = _Reordered(0)
    _keep_ab(before).write(DeltaSink(out)).refresh()
    report = _keep_ab(_Reordered(1)).write(DeltaSink(out)).refresh()
    assert "computed: the plan changed" in str(report)
    rows = DeltaTable(out).to_pyarrow_table().to_pylist()
    assert sorted((r["a"], r["b"]) for r in rows) == [(1, 10), (2, 20)]


def _a_marked_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    """A table that sverify 0.12.1 wrote, over a source that has grown since."""
    src, out = str(tmp_path / "t"), str(tmp_path / "out")
    write_deltalake(src, pa.table({"x": [1, 2]}))
    real = _plugins.runtime
    with monkeypatch.context() as m:
        m.setattr(_plugins, "runtime", lambda *a, **k: {**real(*a, **k), "sverify": "0.12.1"})
        copy_(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh()
    write_deltalake(src, pa.table({"x": [3]}), mode="append")
    return src, out


def _failing_mark(monkeypatch: pytest.MonkeyPatch, when: str) -> None:
    write = DeltaSink._write_property

    def fail(self: DeltaSink, key: str, text: str) -> bool:
        if (when == "set") == ('"faults": []' not in text):
            raise OSError("the mark could not be written")
        return write(self, key, text)

    monkeypatch.setattr(DeltaSink, "_write_property", fail)


def test_a_new_mark_is_set_before_the_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A job that dies between its rows and a mark would leave a record that
    names this release, and nobody would be told: the mark goes first."""
    src, out = _a_marked_table(tmp_path, monkeypatch)
    _failing_mark(monkeypatch, "set")
    with pytest.raises(OSError, match="could not be written"):
        copy_(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh()
    assert sorted(DeltaTable(out).to_pyarrow_table()["x"].to_pylist()) == [1, 2]  # no rows yet
    assert _mark(out) == []


def test_a_cleared_mark_goes_after_the_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If clearing fails, the rows stand and the table is still marked."""
    src, out = _a_marked_table(tmp_path, monkeypatch)
    copy_(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh()
    assert _mark(out) == ["#5711"]
    _failing_mark(monkeypatch, "clear")
    with pytest.raises(OSError, match="could not be written"):
        copy_(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh(audit=True)
    assert _mark(out) == ["#5711"]


def test_an_audit_that_is_the_first_refresh_writes_the_cleared_mark(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The table has no mark yet when the audit clears it: the property is
    written all the same, or the next process tells and marks it again
    (reviewer A, #5786)."""
    src, out = str(tmp_path / "t"), str(tmp_path / "out")
    write_deltalake(src, pa.table({"x": [1, 2]}))
    real = _plugins.runtime
    with monkeypatch.context() as m:
        m.setattr(_plugins, "runtime", lambda *a, **k: {**real(*a, **k), "sverify": "0.12.1"})
        copy_(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh()
    assert _mark(out) == []

    report = copy_(DeltaSource(src, name="t")).write(DeltaSink(out)).refresh(audit=True)
    assert "cleared" in str(report)
    assert DeltaTable(out).metadata().configuration.get(_faults.MARK) is not None
    again = copy_(DeltaSource(src, name="t")).write(DeltaSink(out))
    assert "#5711" not in str(again.refresh())  # not told again
