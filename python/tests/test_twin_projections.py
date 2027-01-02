"""Projections of the same constants at other integer widths each keep their types (#7082)."""

import itertools

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.engine import connect
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import plan_digest, written_plan
from sverify.io import DeltaSink, DeltaSource, IcebergSink

deltalake = pytest.importorskip("deltalake")

WIDTHS = ["int16", "int32", "int64"]
#: A column of one value, at a width.
COLUMNS = {
    "constant": lambda width: ibis.literal(1).cast(width),
    "NULL": ibis.null,
}
IDS = pa.table({"a": pa.array([1, 2], pa.int64())})
T = ibis.table({"a": "int64"}, name="t")


def joined(t: ibis.Table, column: str, widths: tuple[str, ...]) -> ibis.Table:
    """A join of one projection of `t` for each width, as columns `c0`, `c1`, …."""
    parts = [t.select(a="a", **{f"c{i}": COLUMNS[column](w)}) for i, w in enumerate(widths)]
    out = parts[0]
    for part in parts[1:]:
        out = out.join(part.view(), "a")
    return out.select("a", *[f"c{i}" for i in range(len(widths))])


@pytest.mark.parametrize("widths", list(itertools.permutations(WIDTHS)), ids="-".join)
@pytest.mark.parametrize("column", COLUMNS)
@pytest.mark.parametrize("engine", PROFILED)
def test_each_projection_keeps_its_width(engine, column, widths):
    con = connect()
    con.put("t", IDS)
    report = sv.verify(joined(T, column, widths))
    assert report.verdict == sv.Verdict.PROVED
    got = report.run(con, engine)
    assert [str(t) for t in got.schema.types] == ["int64", *widths]
    value = 1 if column == "constant" else None
    assert sorted(tuple(r.values()) for r in got.to_pylist()) == [
        (a, *[value] * len(widths)) for a in (1, 2)
    ]


@pytest.mark.parametrize("first, second", [("INT", "BIGINT"), ("BIGINT", "INT")])
def test_sql_against_duckdb(first, second):
    """Also below a subquery in the select list, which is lifted into a join."""
    duckdb = pytest.importorskip("duckdb")
    one = "(SELECT a, 1::{} AS v, (SELECT max(a) FROM t) AS m FROM t)"
    sql = (
        f"SELECT x.v AS v, y.v AS w FROM {one.format(first)} x "
        f"JOIN {one.format(second)} y ON x.a = y.a"
    )
    own = duckdb.connect()
    own.register("t", IDS)
    con = connect()
    con.put("t", IDS)
    got = sv.verify(sql, tables={"t": {"a": "int64"}}).run(con, "duckdb")
    want = own.sql(sql).to_arrow_table()
    assert got.schema.types == want.schema.types and got.to_pylist() == want.to_pylist()


@pytest.mark.parametrize(
    "column, digest",
    [
        ("constant", "b37fe7c473ebb985e1f53b96cef23894d52a03a9e8572d2c9219f24e1a2162a5"),
        ("NULL", "813a4c55f849078dc9d622e088a1c8bc3e09f0d5607e9580e851cbdb079342ca"),
    ],
)
def test_equal_widths_keep_their_digest(column, digest):
    """The digests from before #7082, which sinks have stored."""
    plan = to_substrait_json(joined(T, column, ("int32", "int32")))
    assert plan_digest(written_plan(plan)) == digest


@pytest.mark.parametrize("sink", ["delta", "iceberg"])
def test_a_sink_stores_the_widths(sink, tmp_path):
    deltalake.write_deltalake(tmp_path / "t", IDS)
    view = sv.transform()(lambda t: joined(t, "constant", ("int64", "int32")))(
        DeltaSource(str(tmp_path / "t"), name="t")
    )
    if sink == "delta":
        view.write(DeltaSink(str(tmp_path / "v"))).refresh()
        stored = deltalake.DeltaTable(str(tmp_path / "v")).to_pyarrow_table()
    else:
        sql = pytest.importorskip("pyiceberg.catalog.sql")
        catalog = sql.SqlCatalog(
            "c", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}"
        )
        catalog.create_namespace("n")
        view.write(IcebergSink(catalog, "n.v")).refresh()
        stored = catalog.load_table("n.v").scan().to_arrow()
    assert [stored.schema.field(c).type for c in ("c0", "c1")] == [pa.int64(), pa.int32()]
