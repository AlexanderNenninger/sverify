"""A table with the name of a CTE that Ibis writes (IB-35, #7005). Ibis reads the CTE in its
place, so sverify refuses to give such a result out, or to read it on its own connection."""

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify.report import violations

NAMES = "has the name of a CTE that Ibis writes"


def connect(backend, *names):
    con = getattr(ibis, backend).connect()
    for name, rows in (("u", "(2), (20), (NULL)"), *((n, "(80)") for n in names)):
        con.raw_sql(f"CREATE TABLE {name} (k INTEGER)")
        con.raw_sql(f"INSERT INTO {name} VALUES {rows}")
    return con


def pairs_of(u, large):
    """Ibis writes the filter, which is read twice, as the CTE `t3`."""
    some = u.filter(_.k > 1)
    return some.union(some).aggregate(m=_.k.max()).cross_join(large).select("k", "m")


@sv.transform(requires={"large": ["k >= 80"]}, ensures=["k >= 80"])
def pairs(u, large):
    return pairs_of(u, large)


@pytest.mark.parametrize("backend", ["duckdb", "sqlite"])
def test_ibis_reads_the_cte(backend):
    """Ibis's bug. If this fails, a release has fixed it, and the refusal can go."""
    con = connect(backend, "t3")
    got = pairs_of(con.table("u"), con.table("t3")).to_pyarrow()["k"].to_pylist()
    assert sorted(got) == [2, 20]


@pytest.mark.parametrize("backend", ["duckdb", "sqlite"])
@pytest.mark.parametrize("name", ["t3", "T3", "t12"])
def test_a_call_refuses_it(backend, name):
    """Any number: a step that the caller adds to the result changes the CTEs'."""
    con = connect(backend, name)
    with pytest.raises(sv.errors.UnsupportedError, match=NAMES):
        pairs(con.table("u"), con.table(name))


@pytest.mark.parametrize("backend", ["duckdb", "sqlite"])
@pytest.mark.parametrize("name, where", [("t3", {"database": "main"}), ("big", {})])
def test_a_schema_or_another_name_runs(backend, name, where):
    con = connect(backend, name)
    out = pairs(con.table("u"), con.table(name, **where))
    assert pairs.report and pairs.report.verdict == "proved"
    assert out.filter(_.k > 0).to_pyarrow()["k"].to_pylist() == [80]


@pytest.mark.parametrize("backend", ["duckdb", "sqlite"])
def test_without_such_a_cte_the_name_is_fine(backend):
    con = connect(backend, "t3")

    @sv.transform(ensures=["k >= 80"])
    def large(t):
        return t.filter(_.k >= 80)

    assert large(con.table("t3")).to_pyarrow()["k"].to_pylist() == [80]


def test_an_alias_of_a_tables_name():
    con = connect("sqlite", "big")
    hidden = con.table("u").alias("big").sql("SELECT k FROM big").cross_join(con.table("big"))
    with pytest.raises(sv.errors.UnsupportedError, match=NAMES):
        violations(hidden.select(_.k), _.k > 5)


@pytest.mark.parametrize("cond", ["k >= 80", _.k >= 80, sv.unique("k")])
def test_a_check_on_the_data_refuses_it(cond):
    """It counted the rows of the CTE."""
    con = connect("duckdb", "t3")
    with pytest.raises(sv.errors.UnsupportedError, match=NAMES):
        violations(pairs_of(con.table("u"), con.table("t3")), cond)


def test_a_table_read_in_a_sql_text():
    con = connect("duckdb", "t3")
    text = con.sql("SELECT k FROM t3", schema={"k": "int32"})
    with pytest.raises(sv.errors.UnsupportedError, match=NAMES):
        violations(pairs_of(con.table("u"), text), "k >= 80")


def test_sverifys_own_connection():
    """The plan is right, so only a read through Ibis is refused, also with a step added."""
    con = sv.connect("duckdb")
    con.put("u", pa.table({"k": pa.array([2, 20, None], pa.int32())}))
    con.put("t3", pa.table({"k": pa.array([80], pa.int32())}))
    out = pairs(con.table("u"), con.table("t3"))
    assert pairs.report and pairs.report.verdict == "proved"
    assert pairs.report.run(con)["k"].to_pylist() == [80]
    for read in (
        out.to_pyarrow,
        out.execute,
        out.filter(_.k > 0).to_pyarrow,
        out.cache,
        lambda: ibis.get_backend(out).create_table("made", out),
    ):
        with pytest.raises(sv.errors.UnsupportedError, match="Report.run"):
            read()
