"""`Pipeline.view(..., resume=stored)` checks the source tables' ids, as a node's
restart does (#5798, I5): a Delta source dropped and created again at the same version has
the stored state's lineage and the rows of another table."""

import shutil
from dataclasses import replace

import pyarrow as pa
from deltalake import write_deltalake

import sverify as sv
from sverify._lineage import table_ids
from sverify.incremental import Pipeline
from sverify.io import DeltaSource
from test_record_runtime import stored_by


def keep(t):
    return t.filter(t.id > 0)


def view(src: str, *, resume=None):
    con = sv.connect("duckdb")
    pipe = Pipeline(con, "duckdb")
    t = pipe.source("t", DeltaSource(src))
    return pipe.view("v", keep(t), resume=resume)


def stored_from(src: str):
    v = view(src)
    stored = stored_by(v, engine="duckdb")
    ids = table_ids(
        v.pipeline.sources,
        v.pipeline.table_ids,
        v.pipeline.lineage("t") | {"t": v.pipeline.versions["t"]},
    )
    return replace(stored, table_ids=ids), v


def test_a_source_recreated_at_the_same_version_is_not_the_stored_state(tmp_path):
    src = str(tmp_path / "a")
    write_deltalake(src, pa.table({"id": [1]}))
    stored, _ = stored_from(src)
    assert stored.table_ids, "a Delta source has an id"
    shutil.rmtree(src)
    write_deltalake(src, pa.table({"id": [2]}))  # version 0 again, another table
    v = view(src, resume=stored)
    assert v.resumed is not None and v.resumed.startswith("computed: a source table was dropped")
    assert v.table.to_pyarrow().column("id").to_pylist() == [2]


def test_the_same_table_still_resumes(tmp_path):
    src = str(tmp_path / "a")
    write_deltalake(src, pa.table({"id": [1]}))
    stored, _ = stored_from(src)
    v = view(src, resume=stored)
    assert v.resumed is not None and v.resumed.startswith("resumed from")
