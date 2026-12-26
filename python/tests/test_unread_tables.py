"""A table that a transform takes and its query doesn't read (#6105): its changes don't stop a
running job, and a `references()` that names it is checked against them."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import PostconditionError, SchemaError
from sverify.io import DeltaSink, DeltaSource

FEED = {"delta.enableChangeDataFeed": "true"}
BREAKS = r"1 row\(s\) of ids violate references\(id, c.cid\)"


class Job:
    """`ids` of the orders `o`, which takes the customers `c` too."""

    def __init__(self, path, engine, feed: bool = True):
        self.path, self.engine = path, engine
        config = FEED if feed else {}
        for name, column in (("o", "id"), ("c", "cid")):
            rows = pa.table({column: [1, 2]})
            write_deltalake(str(path / name), rows, configuration=config)

    def node(self, rule: bool = True, sink: bool = True) -> Any:
        ensures = [sv.references("id", to=("c", "cid"))] if rule else []

        @sv.transform(ensures=ensures, on_unproved="check", on_inferred="ignore")
        def ids(o, c):
            return o.select("id")

        node = ids(*(DeltaSource(str(self.path / n), name=n) for n in ("o", "c")))
        return node.write(DeltaSink(str(self.path / "ids"))) if sink else node

    def put(self, name: str, *values: int) -> None:
        column = {"o": "id", "c": "cid"}[name]
        write_deltalake(str(self.path / name), pa.table({column: values}), mode="append")

    def delete(self, name: str, where: str) -> None:
        DeltaTable(str(self.path / name)).delete(where)

    def stored(self) -> list[int]:
        return sorted(DeltaTable(str(self.path / "ids")).to_pyarrow_table()["id"].to_pylist())


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("sink", [True, False])
@pytest.mark.parametrize("rule", [True, False])
def test_a_change_of_an_unread_table_stops_no_job(tmp_path, engine, sink, rule):
    job = Job(tmp_path, engine)
    node = job.node(rule, sink)
    node.refresh(engine=engine)
    job.put("c", 3)
    node.refresh(engine=engine, audit=True)
    job.put("o", 3)
    node.refresh(engine=engine, audit=True)
    job.delete("c", "cid = 4 or cid = 3" if not rule else "cid = 4")
    job.put("c", 5)
    node.refresh(engine=engine)
    assert sorted(node.to_arrow()["id"].to_pylist()) == [1, 2, 3]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("feed", [True, False], ids=["change feed", "compared"])
def test_an_unread_table_s_change_is_checked_against_stored_rows(tmp_path, engine, feed):
    """A row that both tables get in one batch is fine, and a customer that a stored order
    needs may not go, in this job or while it is down."""
    job = Job(tmp_path, engine, feed)
    node = job.node()
    node.refresh(engine=engine)
    job.put("o", 3)
    with pytest.raises(PostconditionError, match=BREAKS):
        node.refresh(engine=engine)
    assert job.stored() == [1, 2]
    job.put("c", 3)
    node.refresh(engine=engine)
    assert job.stored() == [1, 2, 3]
    job.delete("c", "cid = 1")
    for again in (node, node, job.node()):
        with pytest.raises(PostconditionError, match=BREAKS):
            again.refresh(engine=engine)
        assert job.stored() == [1, 2, 3]
    job.put("c", 1)
    node.refresh(engine=engine)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("lost", [True, False])
def test_an_unread_table_whose_old_files_are_gone(tmp_path, engine, lost):
    """Its change then names no row that was deleted, so every stored row is checked."""
    job = Job(tmp_path, engine, feed=False)
    node = job.node()
    node.refresh(engine=engine)
    rows = pa.table({"cid": [2] if lost else [1, 2, 3]})
    write_deltalake(str(tmp_path / "c"), rows, mode="overwrite")
    DeltaTable(str(tmp_path / "c")).vacuum(0, dry_run=False, enforce_retention_duration=False)
    job.put("o", 2)
    if lost:
        with pytest.raises(PostconditionError, match=BREAKS):
            node.refresh(engine=engine)
        assert job.stored() == [1, 2]
    else:
        node.refresh(engine=engine)
        assert job.stored() == [1, 2, 2]


@pytest.mark.parametrize("rule", [True, False])
def test_an_unread_table_with_another_schema(tmp_path, rule):
    """A contract that names the table was proved over its old columns."""
    job = Job(tmp_path, "duckdb")
    node = job.node(rule)
    node.refresh()
    other = pa.table({"cid": ["1", "2"]})
    write_deltalake(str(tmp_path / "c"), other, mode="overwrite", schema_mode="overwrite")
    if rule:
        with pytest.raises(SchemaError, match="build the pipeline again"):
            node.refresh()
    else:
        node.refresh()
    assert job.stored() == [1, 2]
