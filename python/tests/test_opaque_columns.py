"""Opaque columns (D67, #1958): a binary or map column is carried through a plan
unchanged, and `IS NULL` reads it; every other use is refused, naming the use.
Facts: `duckdb-opaque-carry`, `polars-opaque-carry`, `spark-opaque-carry`."""

import json
import warnings

import ibis
import pyarrow as pa
import pyarrow.compute as pc
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify as sv
from _engines import PROFILED
from sverify._lean_eval import inline_tables
from sverify._unsupported import Unsupported
from sverify.ibis_substrait import to_substrait_json
from sverify.io import DeltaSink, DeltaSource

T = ibis.table({"i": "!int64", "b": "binary", "m": "map<string, int64>"}, name="t")
BLOBS = [b"\x00", b"", None, b"x" * 100_000]
MAPS = [[("a", 1)], [], None, [("b", 2), ("c", None)]]
DATA = pa.table(
    {
        "i": pa.array([1, 2, 3, 4], pa.int64()),
        "b": pa.array(BLOBS, pa.binary()),
        "m": pa.array(MAPS, pa.map_(pa.string(), pa.int64())),
    }
)


def run(report, engine):
    if engine == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
    con = sv.connect()
    con.put("t", DATA)
    return report.run(con, engine)


def maps(column):
    """A map column's values as lists of pairs, whichever Arrow type it comes back as."""

    def pairs(v):
        if isinstance(v, dict):
            return list(v.items())
        return [(e["key"], e["value"]) if isinstance(e, dict) else tuple(e) for e in v]

    return [None if v is None else sorted(pairs(v)) for v in column.to_pylist()]


@pytest.mark.parametrize("engine", PROFILED)
def test_an_opaque_column_is_carried_unchanged(engine):
    q = T.filter(T.i > 0).mutate(j=T.i > 2).order_by("i").limit(10)
    report = sv.verify(q)
    assert report.issues == [], report.issues
    got = run(report, engine)
    assert got.column("b").to_pylist() == BLOBS
    assert maps(got.column("m")) == [None if v is None else sorted(v) for v in MAPS]


@pytest.mark.parametrize("engine", PROFILED)
def test_is_null_reads_an_opaque_column(engine):
    report = sv.verify(T.filter(T.b.notnull() & T.m.isnull()).select("i", "b"))
    assert report.issues == [], report.issues
    assert run(report, engine).column("i").to_pylist() == []
    report = sv.verify(T.filter(T.b.isnull()).select("i"))
    assert run(report, engine).column("i").to_pylist() == [3]


@pytest.mark.parametrize(
    ("build", "use"),
    [
        (lambda t: t.select(n=t.b.cast("string")), "a cast of it"),
        (lambda t: t.select(n=t.b == t.b), "a function, comparison, CASE or cast of it"),
        (lambda t: t.filter(t.b == t.b).select("i"), "a filter on it"),
        (lambda t: t.order_by("b"), "ORDER BY it"),
        (lambda t: t.group_by("b").agg(n=t.i.count()), "a grouping key or an aggregate of it"),
        (lambda t: t.select("i", "b").distinct(), "DISTINCT over it"),
    ],
    ids=["cast", "comparison", "filter", "order", "group", "distinct"],
)
def test_any_other_use_is_refused_naming_it(build, use):
    with pytest.raises(Unsupported, match=use) as e:
        sv.verify(build(T))
    assert "by design" in str(e.value) and "coverage issues" not in str(e.value)


def test_a_binary_constant_is_refused():
    with pytest.raises(Unsupported, match="binary constant is not modelled"):
        sv.verify(T.select(c=ibis.literal(b"x")))


def test_the_reference_evaluator_refuses_an_opaque_column():
    """The model holds no value of an opaque column, so the reference
    evaluates no plan over a table with one."""
    plan = json.loads(to_substrait_json(T.select("i", "b")))
    with pytest.raises(TypeError, match="opaque column"):
        inline_tables(plan, {"t": [(1, b"x", None)]})


def rows(table):
    """The rows of a table with `i`, `b` and maybe `m`, in order, maps as sorted pairs."""
    m = maps(table.column("m")) if "m" in table.column_names else [None] * table.num_rows
    return sorted(
        zip(table.column("i").to_pylist(), table.column("b").to_pylist(), m, strict=True),
        key=repr,
    )


def maintain(engine, tmp_path, data):
    """Refresh a view of `data` with a sink through an insert that repeats every
    row, an update and a delete; after each, the sink equals a recompute. The
    messages that name the driver-side merge."""
    tmp_path.mkdir(exist_ok=True)
    src, out = str(tmp_path / "src"), str(tmp_path / "out")
    write_deltalake(src, data, configuration={"delta.enableChangeDataFeed": "true"})
    node = DeltaSource(src).pipe(lambda o: o.filter(o.i > 1)).write(DeltaSink(out))
    steps = [
        lambda: None,
        lambda: write_deltalake(src, data, mode="append"),
        lambda: DeltaTable(src).update({"i": "i + 10"}, predicate="i = 2"),
        lambda: DeltaTable(src).delete("i = 4"),
    ]
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for step in steps:
            step()
            node.refresh(engine=engine)
            want = DeltaTable(src).to_pyarrow_table().filter(pc.field("i") > 1)
            assert rows(DeltaTable(out).to_pyarrow_table()) == rows(want)
    named = [str(w.message) for w in caught if "driver's memory" in str(w.message)]
    # Said when the refresh builds the view's state, never per merge.
    assert 1 <= len(named) <= len(steps), named
    return named


@pytest.mark.parametrize("engine", PROFILED)
def test_a_maintained_view_adds_up_its_opaque_columns_in_the_driver(engine, tmp_path):
    """Ruling 438: no plan adds up the state of a view with an opaque column
    (D67 refuses one as a grouping key), so the store adds it up in the
    driver's memory and the refresh says so, naming the column; equal binary
    and map values add up, and retractions cancel. Spark compares no map
    values, so a view with a map column is refused there by name (C2)."""
    data = DATA
    if engine == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
        with pytest.raises(Unsupported, match="column `m`.*map"):
            maintain(engine, tmp_path / "map", DATA)
        data = DATA.drop_columns(["m"])
    named = maintain(engine, tmp_path / "view", data)
    # The view says so; a source sealed as rows (its own `Merger`) may too.
    assert any(m.startswith("view `out`:") for m in named), named
    assert all("column `b` (" in m and "binary)" in m for m in named), named
