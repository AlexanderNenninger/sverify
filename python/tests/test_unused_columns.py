"""A column no query mentions blocks nothing (#1484, #1485 item 22): a struct
on the DuckDB writer, a `map` on a Delta source. A query that reads a struct
column still refuses, and the message names the column; a map column is
opaque, carried and never read (D67)."""

import ibis
import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _

import sverify as sv
from sverify.engine import connect, plan_json, put_table, run_plan, written_plan
from sverify.errors import PreconditionError
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import arrow_rows
from sverify.io import DeltaSink, DeltaSource, StaticSource
from sverify.plan_json import Unsupported

pytestmark = pytest.mark.backend("duckdb")

TABLE = pa.table(
    {
        "d": pa.array([1, 2, 3], pa.int64()),
        "e": pa.array([10, 20, 30], pa.int64()),
        "s": pa.array([{"x": 1}, None, {"x": 3}], pa.struct([("x", pa.int64())])),
    }
)
T = ibis.table({"d": "!int64", "e": "!int64", "s": "struct<x: int64>"}, name="t")


@pytest.fixture(scope="module")
def con():
    c = connect()
    put_table(c, "t", TABLE)
    return c


def test_an_unused_struct_column_does_not_block_the_duckdb_writer(con):
    plan = plan_json(con, T.select(T.d, T.e, y=T.d + T.e))
    assert '"s"' not in plan
    rows = arrow_rows(run_plan(con, written_plan(plan), "duckdb"))
    assert sorted(rows) == [(1, 10, 11), (2, 20, 22), (3, 30, 33)]


def test_polars_reads_a_pruned_plan_from_the_whole_table(con):
    """The plan names the columns it reads; the table has one more."""
    plan = plan_json(con, T.select(T.d, y=T.e * 2))
    rows = arrow_rows(run_plan(con, written_plan(plan), "polars"))
    assert sorted(rows) == [(1, 20), (2, 40), (3, 60)]


def test_a_struct_column_the_query_reads_is_still_refused_on_duckdb(con):
    w = written_plan(plan_json(con, T.select(a=T.s.x)))
    with pytest.raises(Exception, match="struct columns have no SQL form yet"):
        run_plan(con, w, "duckdb")


def test_a_struct_column_the_output_carries_is_not_dropped(con):
    assert '"s"' in plan_json(con, T.filter(T.d > 1))


def test_an_unused_struct_column_does_not_block_verify():
    sql = sv.verify("SELECT d, e, d + e AS y FROM t", tables={"t": T.schema()}, ensures=["y > 0"])
    ibis_ = sv.verify(T.select(T.d, T.e, y=T.d + T.e), ensures=[_.y > 0])
    for report in (sql, ibis_):
        assert "struct columns have no SQL form" not in str(report)


@pytest.mark.parametrize("dtype", ["binary", "map<string, int64>"])
def test_an_unused_column_does_not_block_a_sql_condition_on_ibis(dtype):
    """A SQL `ensures` on an Ibis transformation reads it through a SQL model,
    which the producer's pruning did not see into (#1958)."""
    t = ibis.table({"id": "int64", "x": dtype}, name="t")
    report = sv.verify(t.select("id"), requires={"t": ['"id" > 0']}, ensures=['"id" > 0'])
    assert report.issues == []


def test_a_condition_on_the_column_keeps_it_in_every_plan():
    """`requires` mentions `s`, the transformation does not: one schema for `t`."""
    report = sv.verify(T.select(T.d), requires={"t": [_.s.isnull() | (_.d > 0)]}, ensures=[_.d > 0])
    assert report.verdict is not None


@pytest.fixture
def delta(tmp_path):
    table = pa.table(
        {
            "id": pa.array([1, 2], pa.int64()),
            "amt": pa.array([3, 4], pa.int64()),
            "m": pa.array([[("a", "b")], [("c", "d")]], pa.map_(pa.string(), pa.string())),
        }
    )
    write_deltalake(tmp_path / "t", table)
    return DeltaSource(str(tmp_path / "t"))


def test_an_unused_map_column_does_not_refuse_a_delta_table(delta):
    delta.pipe(lambda t: t.group_by("id").agg(total=t.amt.sum()))


def test_a_map_column_the_query_carries_is_read(delta):
    """An opaque column (D67) passes through; nothing reads its values."""
    delta.pipe(lambda t: t.select("id", "m"))


@pytest.mark.parametrize(
    "build",
    [
        lambda t: t.select(y=ibis.literal(b"A")),
        lambda t: t.select(y=ibis.literal(None, type="binary")),
    ],
    ids=["constant", "null"],
)
def test_a_binary_constant_is_refused_by_design(build):
    """Ruling 186 (#1918): sverify reads no binary values, and says how to get
    around it without an engine's own text form of a BLOB. A binary column is
    carried (`test_opaque_columns.py`)."""
    t = ibis.table({"id": "int64", "x": "binary"}, name="t")
    with pytest.raises(Exception, match="encode it as text at the source"):
        sv.verify(build(t))


def test_a_function_condition_reads_the_column_at_its_position():
    """#4352, M10: a function reads the table it is given, also by position.
    It is bound once over the full schema, so `u[2]` is `b` though the struct
    before it is left out of the plans, and `a // c` still needs `c != 0`."""
    t = ibis.table({"a": "int64", "s": "struct<x: int64>", "b": "int64", "c": "int64"}, name="t")

    def b_nonzero(u):
        return u[2] != 0

    report = sv.verify(t.select(y=t.a // t.c), requires={"t": [b_nonzero]}, on_inferred="ignore")
    assert "(_['c'] != 0)" in str(report.suggested_requires["t"])


def test_a_positional_condition_reads_the_column_at_its_position():
    """#4628, #4641 F1: `_[2]` is bound to `b` over the full schema, before
    the struct before it is left out of the plans, so it never reads `c`: `a
    // c` still needs `c != 0`."""
    t = ibis.table({"a": "int64", "s": "struct<x: int64>", "b": "int64", "c": "int64"}, name="t")
    report = sv.verify(t.select(y=t.a // t.c), requires={"t": [_[2] != 0]}, on_inferred="ignore")
    assert "(_['c'] != 0)" in str(report.suggested_requires["t"])


def test_a_positional_condition_in_the_middle_reads_the_column_at_its_position():
    """#4641 F1: `_[1]` of three columns is `b` over the schema and over its
    reversal alike; bound before the struct is left out, it never reads `c`."""
    t = ibis.table({"s": "struct<x: int64>", "b": "int64", "c": "int64"}, name="t")
    y = ibis.literal(100) // t.c
    report = sv.verify(t.select(y=y), requires={"t": [_[1] != 0]}, on_inferred="ignore")
    assert "(_['c'] != 0)" in str(report.suggested_requires["t"])


def test_a_positional_condition_is_checked_on_the_column_at_its_position():
    """#4641, slice 1: the transformation reads `a` only, and `_[2] > 0` is
    about `b`. `b = -1` violates it, though `c`, at position 2 once the struct
    is left out, is 1: the data check refuses."""
    t = ibis.table({"s": "struct<x: int64>", "a": "int64", "b": "int64", "c": "int64"}, name="t")
    con = connect()
    con.create("t", t.schema(), [({"x": 1}, 1, -1, 1)])
    report = sv.verify(t.select(y=t.a), requires={"t": [_[2] > 0]}, on_inferred="ignore")
    with pytest.raises(PreconditionError, match=r"violate \(_\[2\] > 0\)"):
        report.check_inputs(con)


def test_a_condition_on_a_column_named_with_a_space_keeps_that_column():
    """#4641 F1: the columns a condition reads are those it reads over the
    schema, not the words of its label: `my s` is one column, and the struct
    the condition reads stays in the plans."""
    t = ibis.table({"my s": "struct<x: int64>", "a": "int64", "c": "int64"}, name="t")
    report = sv.verify(
        t.select(y=t.a // t.c), requires={"t": [_["my s"].x > 0, _.c != 0]}, on_inferred="ignore"
    )
    assert report.verdict == sv.Verdict.PROVED


@pytest.mark.parametrize("dtype", ["UUID", "UTINYINT", "INTERVAL"])
@pytest.mark.parametrize(
    "query",
    [
        "SELECT w FROM z r(x, y, w)",
        "SELECT y FROM z r(x, y)",
        "SELECT w FROM (z CROSS JOIN v) r(x, y, w)",
        "SELECT w FROM ((SELECT c FROM v) s CROSS JOIN z) AS r(x, y, w)",
        "SELECT z.a, v.c FROM z NATURAL JOIN v",
        "SELECT COUNT(*) AS n FROM z NATURAL LEFT JOIN v",
    ],
)
def test_a_column_sql_reads_without_its_name_is_not_dropped(query, dtype):
    """A table's column list and a NATURAL JOIN read a column the query never
    writes: without it, the list named the next one and the join lost its key (#6382)."""
    tables = {
        "z": {"k": "INTEGER", "u": dtype, "a": "INTEGER", "b": "INTEGER"},
        "v": {"k": "INTEGER", "u": dtype, "c": "INTEGER"},
    }
    with pytest.raises(Unsupported, match="column 'u' of '[vz]'"):
        sv.verify(query, tables=tables)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT p.k FROM p WHERE EXISTS (SELECT 1 FROM z WHERE U IS NULL)",
        "SELECT p.k FROM p WHERE p.k IN (SELECT z.k FROM z WHERE U IS NOT NULL)",
    ],
)
def test_a_name_in_another_case_keeps_its_column(query):
    """DuckDB reads `U` as `z.u`: with that column dropped, sverify read the
    `u` of `p`, the query around it (#6382)."""
    tables = {
        "z": {"k": "INTEGER", "u": "UUID", "a": "INTEGER"},
        "p": {"k": "INTEGER", "u": "INTEGER"},
    }
    with pytest.raises(Unsupported, match="column 'u' of 'z'"):
        sv.verify(query, tables=tables)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT z.a, r.i FROM z, range(3) AS r(i)",
        "SELECT z.a, r.i FROM z, (VALUES (1), (2)) AS r(i)",
        "SELECT r.i FROM (SELECT a FROM z) AS r(i)",
        "SELECT r.i FROM ((SELECT a FROM z)) AS r(i)",
        "WITH c(i) AS (SELECT a FROM z) SELECT i FROM c",
        "SELECT COUNT(*) AS n FROM z JOIN v USING (k)",
    ],
)
def test_a_list_over_a_query_or_function_drops_the_unread_column(query):
    """What it names is written: the column of an unread type still blocks nothing."""
    tables = {
        "z": {"k": "INTEGER", "u": "UUID", "a": "INTEGER"},
        "v": {"k": "INTEGER", "u": "UUID", "c": "INTEGER"},
    }
    assert sv.verify(query, tables=tables).verdict == sv.Verdict.PROVED


NESTED = {
    "struct": pa.array(
        [{"x": 1, "y": "a"}, None], pa.struct([("x", pa.int32()), ("y", pa.string())])
    ),
    "list of structs": pa.array([[{"x": 1}], None], pa.list_(pa.struct([("x", pa.int32())]))),
    "fixed-size binary": pa.array([b"0" * 16, None], pa.binary(16)),
    "list of fixed-size binaries": pa.array([[b"ab"], None], pa.list_(pa.binary(2))),
    "uuid": pa.ExtensionArray.from_storage(pa.uuid(), pa.array([b"0" * 16, None], pa.binary(16))),
    "unsigned": pa.array([1, None], pa.uint64()),
}
ENGINES = [pytest.param(e, marks=pytest.mark.backend(e)) for e in ("duckdb", "polars", "spark")]
STEPS = {
    "ibis": lambda w: w.select("k"),
    "sql": sv.sql("SELECT k FROM w", name="w"),
    "sql in another case": lambda w: sv.sql("SELECT K AS k FROM W", tables={"w": w}),
    "sql over ibis": lambda w: sv.sql("SELECT k FROM v", tables={"v": w.filter(_.k > 0)}),
    "ibis over sql": lambda w: sv.sql("SELECT k FROM w", tables={"w": w}).filter(_.k > 0),
}


def nested(kind: str) -> pa.Table:
    return pa.table({"k": pa.array([1, 2], pa.int32()), "c": NESTED[kind]})


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("kind", NESTED)
def test_a_query_runs_beside_a_column_of_any_type(kind, engine):
    """#6515: a list of structs was kept. #6517: a type Ibis doesn't read stopped the run."""
    con = sv.connect()
    con.put("w", nested(kind))
    typed = {"k": "INTEGER", "c": "STRUCT(x INTEGER)[]" if "structs" in kind else "UUID"}
    for table in (con.table("w"), typed):
        report = sv.verify("SELECT k FROM w", tables={"w": table})
        assert report.verdict == sv.Verdict.PROVED
        assert sorted(report.run(con, engine)["k"].to_pylist()) == [1, 2]


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize("kind", NESTED)
def test_a_refresh_runs_beside_a_column_of_any_type(kind, step, engine, tmp_path):
    """#6516: a `sv.sql` step kept every column of its source."""
    table = nested(kind)
    source = StaticSource(table, name="w", version=1)
    node = source.pipe(STEPS[step]).write(DeltaSink(str(tmp_path / "b")))
    node.refresh(engine=engine)
    assert sorted(DeltaTable(str(tmp_path / "b")).to_pyarrow_table()["k"].to_pylist()) == [1, 2]


@pytest.mark.parametrize("query", ["SELECT c FROM w", "SELECT * FROM w", "SELECT k FROM w r(k, d)"])
def test_a_type_no_plan_holds_is_refused_by_name_where_it_is_read(query):
    con = sv.connect()
    con.put("w", nested("fixed-size binary"))
    with pytest.raises(Unsupported, match=r"column 'c' of 'w'.*fixed_size_binary\[16\]"):
        sv.verify(query, tables={"w": con.table("w")})


@pytest.mark.parametrize("dtype", ["struct<>", "array<struct<>>", "map<string, struct<>>"])
def test_a_struct_without_fields_is_left_out(dtype):
    """Spark's loader has no type for it either."""
    t = ibis.table({"id": "int64", "x": dtype}, name="t")
    for step in (t.select("id"), sv.sql("SELECT id FROM t", tables={"t": t})):
        assert '"x"' not in to_substrait_json(step)


@pytest.mark.parametrize("dtype", ["binary", "map<string, int64>"])
def test_a_sql_step_carries_an_opaque_column_as_it_did(dtype):
    """The digest of a stored result is of a plan with the column: without it, an upgrade
    would compute the table again."""
    t = ibis.table({"id": "int64", "x": dtype}, name="t")
    assert '"x"' in to_substrait_json(sv.sql("SELECT id FROM t", tables={"t": t}))
    assert '"x"' not in to_substrait_json(t.select("id"))
