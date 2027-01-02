"""Delta tables below a folder `name=value`, which DuckDB reads as a partition by default,
and then gives its value in every row of the table's own column of that name (#7123)."""

from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED
from sverify._scan import Scan
from sverify.engines.parts import WEIGHT
from sverify.io import DeltaSink, DeltaSource
from sverify_duckdb import database
from sverify_duckdb.database import Resident
from sverify_duckdb.sink import positions, rewrite

T = pa.table({"id": [1, 2, None, 4], "region": ["de", "eu", "", None]})
#: The folder's value for a column of the table, also in another case, empty, and of
#: another type than the column's. `other` is no column of it.
FOLDERS = ["region=eu", "REGION=eu", "region=", "id=7", "id=x", "other=1", "region=eu/id=7"]


def bag(rows: list[dict[str, Any]]) -> list[str]:
    return sorted(repr(tuple(r.values())) for r in rows)


def rows(engine: str, scan: Any) -> list[dict[str, Any]]:
    if engine == "duckdb":
        from sverify_duckdb.scan import read_scan

        return read_scan(scan).to_pylist()
    from sverify_polars.scan import lazy_scan

    return lazy_scan(scan).collect().to_arrow().to_pylist()


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("by", [None, "region", "id"])
@pytest.mark.parametrize("folder", FOLDERS)
def test_a_scan_reads_the_files_own_values(tmp_path, folder: str, by: str | None, engine) -> None:
    """Also of a table that is partitioned itself: below `region=eu` lie `region=de` and the
    others, with their values in the log."""
    path = tmp_path / folder / "t"
    path.mkdir(parents=True)
    write_deltalake(path, T, partition_by=by)
    snap = DeltaSource(str(path))._native()
    assert snap is not None
    want = T if by != "region" else T.set_column(1, "region", pa.array(["de", "eu", None, None]))
    assert bag(rows(engine, snap.scan)) == bag(want.to_pylist())


def _deletes(table: pa.Table) -> Resident:
    """One copy of each row of `table`, as the deletes of a change."""
    change = table.append_column(WEIGHT, pa.array([-1] * table.num_rows, pa.int64()))
    name = Resident.new_name()
    with database.shared_cursor("test_hive_folders") as db:
        db.register("__chg", change)
        db.execute(f'CREATE TABLE main."{name}" AS SELECT * FROM __chg')
        db.unregister("__chg")
    return Resident(name, change.schema)


@pytest.mark.parametrize("helper", [False, True], ids=["plain", "with a column file_row_number"])
@pytest.mark.parametrize("folder", FOLDERS)
def test_a_sink_deletes_the_row_itself_and_keeps_the_others(tmp_path, folder, helper) -> None:
    """Every row looked like `eu`, so the first one was deleted, and the others were written
    back with that value."""
    table = T.append_column("file_row_number", pa.array([9, 8, 7, 6])) if helper else T
    path = tmp_path / folder / "f.parquet"
    path.parent.mkdir(parents=True)
    pq.write_table(table, path)
    gone = positions(Scan((str(path),), table.schema), _deletes(table.slice(1, 1)))
    assert gone is not None and gone.column("pos").to_pylist() == [1]
    new = str(tmp_path / folder / "new.parquet")
    assert rewrite(str(path), gone.select(["pos"]), new) == 3
    with pq.ParquetFile(new) as file:  # `read_table` takes the folder for a partition too
        left = file.read()
    assert left.schema.names == table.schema.names
    assert left.to_pylist() == [r for i, r in enumerate(table.to_pylist()) if i != 1]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_node_below_such_folders_stores_the_tables_rows(tmp_path, monkeypatch, engine) -> None:
    """Source, state and sink, over appends, deletes, a restart and the audit."""
    lake = tmp_path / "region=eu" / "n=7"
    lake.mkdir(parents=True)
    orders, out = str(lake / "orders"), str(lake / "out")
    write_deltalake(orders, T)

    @sv.transform()
    def counted(orders):
        return orders.group_by("region").agg(n=orders.count())

    @sv.transform()
    def copied(orders):
        return orders.select("id", "region")

    def stored(name: str) -> list[dict[str, Any]]:
        return DeltaTable(out + name).to_pyarrow_table().to_pylist()

    def check(now: pa.Table, **options: Any) -> None:
        source = DeltaSource(orders, name="orders")
        for name, f in (("counted", counted), ("copied", copied)):
            f(source).write(DeltaSink(out + name)).refresh(engine=engine, **options)
        assert bag(stored("copied")) == bag(now.to_pylist())
        regions = now["region"].to_pylist()
        want = [{"region": r, "n": regions.count(r)} for r in {*regions}]
        assert bag(stored("counted")) == bag(want)

    check(T)
    write_deltalake(orders, T.slice(0, 2), mode="append")
    check(pa.concat_tables([T, T.slice(0, 2)]))
    left = T.slice(2, 2)  # `eu` leaves, and its copies
    write_deltalake(orders, left, mode="overwrite")
    check(left)
    check(left, audit=True)
