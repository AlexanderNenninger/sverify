"""Iceberg tables in folders whose names read as something else: a pattern for the engines'
readers, or an encoded URI (#6413). Beside each folder lies the one that the name would lead
to, with a copy of the table that holds other rows."""

import shutil
import warnings
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pyiceberg.catalog.sql import SqlCatalog

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED
from sverify._scan import Scan
from sverify.errors import UnsupportedError
from sverify.io import IcebergSink, IcebergSource

X = pa.schema([("x", pa.int64())])
#: A folder's name, and the folder that it leads to when it is misread.
NAMES = [("[a]", "a"), ("a*b", "a-b"), ("a%20b", "a b")]


class Lake:
    """A table `db.t` with the rows 1, 2, 3 in the folder `name`, and its copy in `other`."""

    def __init__(self, root: Path, name: str, other: str):
        warnings.filterwarnings("ignore", module="pyiceberg")
        (root / name).mkdir()
        self.catalog = SqlCatalog(
            "c", uri=f"sqlite:///{root}/c.db", warehouse=f"file://{root}/{name}"
        )
        self.catalog.create_namespace("db")
        self.table = self.catalog.create_table("db.t", schema=X)
        self.table.append(pa.table({"x": [1, 2, 3]}, schema=X))
        self.decoy = root / other
        shutil.copytree(root / name, self.decoy)
        for file in self.decoy.rglob("*.parquet"):
            rows = pa.table({"x": [100, 100, 100]}, schema=X)
            pq.write_table(rows.cast(pq.read_schema(file)), file)
        self.held = self.files()

    def files(self) -> set[Path]:
        return set(self.decoy.rglob("*"))


def rows(engine: str, scan: Any) -> list[int]:
    if engine == "duckdb":
        from sverify_duckdb.scan import read_scan

        return sorted(read_scan(scan)["x"].to_pylist())
    from sverify_polars.scan import lazy_scan

    return sorted(lazy_scan(scan).collect()["x"].to_list())


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize(("name", "other"), NAMES)
def test_a_scan_reads_the_table_and_not_the_folder_beside_it(tmp_path, name, other, engine) -> None:
    lake = Lake(tmp_path, name, other)
    snap = IcebergSource(lake.catalog, "db.t")._native()
    assert snap is not None
    assert rows(engine, snap.scan) == [1, 2, 3]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(("name", "other"), NAMES)
def test_a_job_stays_in_its_folder(tmp_path, name, other, engine) -> None:
    lake = Lake(tmp_path, name, other)

    @sv.transform()
    def copy(t):
        return t.select("x")

    node = copy(IcebergSource(lake.catalog, "db.t", name="t")).write(
        IcebergSink(lake.catalog, "db.out")
    )

    def out() -> list[int]:
        return sorted(lake.catalog.load_table("db.out").scan().to_arrow()["x"].to_pylist())

    node.refresh(engine=engine)
    assert out() == [1, 2, 3]
    lake.table.append(pa.table({"x": [4, 5]}, schema=X))
    node.refresh(engine=engine)
    lake.table.delete("x = 2")
    node.refresh(engine=engine)
    assert out() == [1, 3, 4, 5]
    assert lake.files() == lake.held


@pytest.mark.parametrize("bare", [True, False], ids=["the file", "its neighbour"])
def test_the_check_for_field_ids_reads_the_scans_own_file(tmp_path, bare: bool) -> None:
    """A file without field ids would read as NULL, whatever a file whose name it matches
    has (#5922)."""
    ids = pa.schema([X.field("x").with_metadata({"PARQUET:field_id": "1"})])
    file, neighbour = tmp_path / "a[b].parquet", tmp_path / "ab.parquet"
    pq.write_table(pa.table({"x": [1]}, schema=X if bare else ids), file)
    pq.write_table(pa.table({"x": [100]}, schema=ids if bare else X), neighbour)
    scan = Scan((str(file),), X, field_ids=(1,))
    if bare:
        with pytest.raises(UnsupportedError, match="no Parquet field ids"):
            rows("duckdb", scan)
    else:
        assert rows("duckdb", scan) == [1]
