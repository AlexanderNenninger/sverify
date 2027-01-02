"""Rows that another tool deletes with a deletion vector, as Spark and Databricks do where
`delta.enableDeletionVectors` is on. The log names a file by its path and its vector."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import struct
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify import _quarantine
from sverify.io import DeltaSink, DeltaSource

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from sverify.io.delta import _read  # noqa: E402
from test_io_delta import FIXTURE_DV  # noqa: E402

T0 = dt.datetime(2026, 11, 3)
SAMPLES = pa.schema([("host", pa.string()), ("ts", pa.timestamp("us")), ("cpu", pa.int64())])
DIGITS = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ.-:+=^!/*?&<>()[]{}@%$#"


def z85(data: bytes) -> str:
    data += b"\0" * (-len(data) % 4)
    words = struct.iter_unpack(">I", data)
    return "".join(DIGITS[n // 85**i % 85] for (n,) in words for i in (4, 3, 2, 1, 0))


def delete_by_vector(table: Path, column: str, value: Any) -> None:
    """`DELETE FROM table WHERE column = value` of a value that one file has: the file
    stays, and a vector names its deleted rows. deltalake can't write one."""
    log = table / "_delta_log"
    actions = [json.loads(x) for f in sorted(log.glob("*.json")) for x in f.open()]
    live = {Path(f).name for f in DeltaTable(str(table)).file_uris()}
    for add in (a["add"] for a in actions if "add" in a and Path(a["add"]["path"]).name in live):
        held = pq.read_table(table / unquote(add["path"]), partitioning=None)[column].to_pylist()
        if at := [i for i, v in enumerate(held) if v == value]:
            break
    else:
        raise AssertionError(f"no file has {value!r}")
    protocol = [a["protocol"] for a in actions if "protocol" in a][-1]
    protocol |= {"minReaderVersion": 3, "minWriterVersion": 7}
    needs = {"readerFeatures": set(), "writerFeatures": {"changeDataFeed", "checkConstraints"}}
    for k, features in needs.items():
        protocol[k] = sorted({*protocol.get(k, []), *features, "deletionVectors"})
    bitmap = struct.pack("<IIHHI", 12346, 1, 0, len(at) - 1, 16)
    raw = struct.pack("<iQI", 1681511377, 1, 0) + bitmap + struct.pack(f"<{len(at)}H", *at)
    vector = {"storageType": "i", "pathOrInlineDv": z85(raw), "sizeInBytes": len(raw)}
    stats = json.dumps(json.loads(add["stats"]) | {"tightBounds": False})
    commit = [
        {"commitInfo": {"timestamp": 0, "operation": "DELETE", "operationParameters": {}}},
        {"protocol": protocol},
        {"remove": {"path": add["path"], "deletionTimestamp": 0, "dataChange": True}},
        {"add": add | {"deletionVector": vector | {"cardinality": len(at)}, "stats": stats}},
    ]
    entry = log / f"{len(list(log.glob('*.json'))):020d}.json"
    entry.write_text("\n".join(map(json.dumps, commit)) + "\n")


@sv.transform(
    requires={
        "samples": [
            sv.arrives_within("ts", dt.timedelta(hours=1)),
            _.ts >= dt.datetime(2000, 1, 1),
            _.ts < dt.datetime(2100, 1, 1),
            _.cpu.notnull(),
            _.cpu >= 0,
            _.cpu < 1000,
        ]
    }
)
def hourly(samples: Any) -> Any:
    hour = samples.ts.truncate("h")
    return samples.group_by(hour=hour, host=samples.host).aggregate(cpu=samples.cpu.sum())


class Hourly:
    """A job whose buckets are final an hour later, so a row deleted from one stays deleted."""

    def __init__(self, path: Path, engine: str) -> None:
        self.samples, self.out, self.engine = path / "samples", path / "hourly", engine
        self.put(("a", 5, 1), ("b", 10, 2), ("a", 70, 3), ("a", 190, 4))
        self.node = hourly(DeltaSource(str(self.samples))).write(DeltaSink(str(self.out)))
        self.refresh()

    def put(self, *samples: tuple[str, int, int]) -> None:
        at = [(h, T0 + dt.timedelta(minutes=m), c) for h, m, c in samples]
        rows = [dict(zip(SAMPLES.names, r, strict=True)) for r in at]
        cdf = {"delta.enableChangeDataFeed": "true"}
        table = pa.Table.from_pylist(rows, schema=SAMPLES)
        write_deltalake(self.samples, table, mode="append", configuration=cdf)

    def refresh(self) -> None:
        self.node.refresh(engine=self.engine)

    def rows(self) -> list[tuple[str, int, int]]:
        held = _read(DeltaTable(str(self.out))).to_pylist()
        return sorted((r["host"], r["hour"].hour, r["cpu"]) for r in held)


@pytest.mark.parametrize("engine", PROFILED)
def test_a_change_to_a_file_with_deleted_rows(tmp_path: Path, engine: str) -> None:
    """#6909: the file stayed beside its new copy, and the deleted row came back."""
    job = Hourly(tmp_path, engine)
    delete_by_vector(job.out, "host", "b")
    assert job.rows() == [("a", 0, 1), ("a", 1, 3), ("a", 3, 4)]
    for minute, total in ((205, 14), (210, 24)):
        job.put(("a", minute, 10))
        job.refresh()
        assert job.rows() == [("a", 0, 1), ("a", 1, 3), ("a", 3, total)]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_change_beside_a_file_with_deleted_rows(tmp_path: Path, engine: str) -> None:
    job = Hourly(tmp_path, engine)
    job.put(("c", 250, 5))
    job.refresh()
    delete_by_vector(job.out, "host", "b")
    job.put(("c", 255, 1), ("d", 256, 2))
    job.refresh()
    want = [("a", 0, 1), ("a", 1, 3), ("a", 3, 4), ("c", 4, 6), ("d", 4, 2)]
    assert job.rows() == want


@pytest.mark.parametrize("engine", PROFILED)
def test_a_replace_over_deleted_rows(tmp_path: Path, engine: str) -> None:
    def rows(*ids: int) -> pa.Table:
        return pa.table({"id": pa.array(ids, pa.int64())})

    source, out = tmp_path / "t", tmp_path / "out"
    write_deltalake(source, rows(1, 2, 3))

    def refresh() -> None:
        node = sv.transform()(lambda t: t.select("id"))(DeltaSource(str(source), name="t"))
        node.write(DeltaSink(str(out))).refresh(engine=engine)

    refresh()
    delete_by_vector(out, "id", 2)
    refresh()
    assert sorted(_read(DeltaTable(str(out)))["id"].to_pylist()) == [1, 2, 3]


def test_a_quarantine_table_with_deleted_rows(tmp_path: Path) -> None:
    sink = DeltaSink(str(tmp_path / "aside"))
    held = _quarantine.Quarantined(pa.schema([("x", pa.int64())]))
    for x in (1, 2):
        entry = _quarantine.Entry({"x": x}, 1, ["c"], "r", 0, dt.datetime.now(dt.UTC))
        held.entries[_quarantine._key(entry.row)] = entry
    rows = _quarantine.table_rows("orders", {"t": held})
    sink._write_quarantine(rows, {})
    delete_by_vector(tmp_path / "aside", "row", rows["row"][0].as_py())
    left = _read(DeltaTable(str(tmp_path / "aside")))
    assert left["row"].to_pylist() == [rows["row"][1].as_py()]
    sink._write_quarantine(rows, {})
    assert _read(DeltaTable(str(tmp_path / "aside"))).num_rows == 2


def test_a_batch_that_brings_deleted_rows_back(tmp_path: Path) -> None:
    """`RESTORE` lists the file without its vector: both versions have the file, with other
    rows. Such a table is read as a whole."""
    shutil.copytree(FIXTURE_DV, tmp_path / "dv")
    log = tmp_path / "dv" / "_delta_log"
    [delete] = [json.loads(x)["add"] for x in (log / f"{2:020d}.json").open() if '"add"' in x]
    add = {k: v for k, v in delete.items() if k != "deletionVector"}
    gone = {k: delete[k] for k in ("path", "deletionVector")}
    info = {"timestamp": 0, "operation": "RESTORE", "operationParameters": {}}
    remove = gone | {"deletionTimestamp": 0, "dataChange": True}
    commit = [{"commitInfo": info}, {"remove": remove}, {"add": add}]
    (log / f"{3:020d}.json").write_text("\n".join(map(json.dumps, commit)) + "\n")
    batch = DeltaSource(str(tmp_path / "dv")).changes(2, 3)
    assert batch.changes is None and batch.snapshot is not None
    assert "can only be read together" in str(batch.fallback)
    assert {2, 4} <= set(batch.snapshot["id"].to_pylist())
