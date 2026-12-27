"""A run leaves out the ordinal that keeps Lean's row order where the
observation doesn't read the order (ruling 223 O2, ruling 300 Q4): under every
lens whose `rows` is not `"sequence"`, on the lens alone, and under a sequence
lens where the checker proved the report sequence-determined on a checked run
(`check_sequence_determined_sound`). The result is one `Rel.Allowed` allows:
on these rows, the run with the ordinal's, as the lens compares, on each engine
whose runner numbers rows."""

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _snowflake import snowflake_param
from sverify import report as report_module
from sverify.engine import written_plan
from sverify.sql import to_sql
from sverify_duckdb.dialect import DUCKDB
from sverify_spark.dialect import SPARK

pytestmark = pytest.mark.backend("duckdb")

T = ibis.table({"id": "int64", "g": "int64", "v": "int64"}, name="t")
REQUIRES = {"t": [_.id.notnull(), sv.unique("id")]}
SEQUENCE = sv.equivalent(rows="sequence")

FREE = {
    "top-n by a key": (T.order_by("id").limit(3), None),
    "top-n by a key, in sequence": (T.order_by("id").limit(3), SEQUENCE),
    "window ordered by a key": (
        T.mutate(n=ibis.row_number().over(group_by="g", order_by="id")),
        None,
    ),
    "aggregate": (T.group_by("g").agg(s=T.v.sum()), None),
}
#: Plans whose ties are open in the reference: a multiset lens leaves them open
#: on the engine too. `ROWS` has no ties on `g`'s three lowest rows or on `v`.
OPEN = {
    "top-n with ties": (T.order_by("g").limit(3), None),
    "window with ties": (T.mutate(n=ibis.row_number().over(group_by="g", order_by="v")), None),
}
ROWS = pa.table(
    {
        "id": [7, 3, 9, 1, 5, 2, 8],
        "g": [1, 2, 1, 2, 1, 3, 3],
        "v": [10, 20, 30, 40, 50, 60, 70],
    }
)


def _con():
    con = sv.connect()
    con.put("t", ROWS)
    return con


def _report(case: tuple):
    expr, lens = case
    return sv.verify(expr, requires=REQUIRES, ensures=[lens] if lens else [])


def _with_ordinal(report, monkeypatch) -> None:
    """Make `report`'s runs keep the ordinal, as before ruling 300 Q4."""
    monkeypatch.setattr(report, "_run_rows", lambda *a, **k: (None, None))


def _spy(monkeypatch) -> list:
    """The `rows` each run hands its runner, on either route."""
    seen: list = []
    for name in ("_run_plan", "run_guard_free"):
        real = getattr(report_module, name)

        def spy(*args, _real=real, **kw):
            seen.append(kw.get("rows"))
            return _real(*args, **kw)

        monkeypatch.setattr(report_module, name, spy)
    return seen


def _as_lens(t: pa.Table, lens) -> list:
    rows = [tuple(r.values()) for r in t.to_pylist()]
    return rows if lens is SEQUENCE else sorted(rows)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("case", FREE, ids=list(FREE))
def test_a_checked_run_drops_the_ordinal_and_gives_the_same_rows(engine, case, monkeypatch):
    """O4: with and without the ordinal, equal as the lens compares."""
    pytest.importorskip(engine)
    report = _report(FREE[case])
    seen = _spy(monkeypatch)
    without = report.run(_con(), engine)
    with monkeypatch.context() as m:
        _with_ordinal(report, m)
        with_ordinal = report.run(_con(), engine)
    assert seen == ["multiset", None]
    lens = FREE[case][1]
    assert _as_lens(without, lens) == _as_lens(with_ordinal, lens)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("case", OPEN, ids=list(OPEN))
def test_open_rows_drop_the_ordinal_under_a_multiset_lens(engine, case, monkeypatch):
    """Ties a LIMIT or a window's numbering picks among are open in
    `Rel.Allowed`, so a multiset lens drops the ordinal for them too, on the
    lens alone: also on a run that checks no preconditions (O2)."""
    pytest.importorskip(engine)
    report = _report(OPEN[case])
    assert not report._exact
    seen = _spy(monkeypatch)
    without = report.run(_con(), engine, check_requires=False)
    with monkeypatch.context() as m:
        _with_ordinal(report, m)
        with_ordinal = report.run(_con(), engine, check_requires=False)
    assert seen == ["multiset", None]
    assert _as_lens(without, None) == _as_lens(with_ordinal, None)


def test_a_sequence_lens_keeps_the_ordinal_on_an_unchecked_run(monkeypatch):
    """Under `rows="sequence"` the numbering goes only on a checked run of a
    sequence-determined report: the proof rests on the preconditions."""
    report = _report(FREE["top-n by a key, in sequence"])
    seen = _spy(monkeypatch)
    report.run(_con(), "duckdb", check_requires=False)
    report.run(_con(), "duckdb")
    assert seen == [None, "multiset"]


def test_duckdb_reads_its_inputs_without_numbering_them():
    """Without the ordinal, DuckDB's SQL reads no `rowid`, so an input needs
    no copy (O4)."""
    report = _report(FREE["window ordered by a key"])
    assert report.internal_plan is not None
    plan = written_plan(report.internal_plan)
    assert DUCKDB.row_ordinal() in to_sql(plan, DUCKDB)
    assert DUCKDB.row_ordinal() not in to_sql(plan, DUCKDB, rows="multiset", deterministic=True)


#: Each case and the place of its sort key, `g`, in the output.
SORTED = {
    "sort": (T.order_by("g"), 1),
    "sort, selected": (T.order_by(ibis.desc("g")).select("g", "v"), 0),
    "top-n": (T.order_by("g").limit(4, offset=1), 1),
}


def _sorted_plan(expr):
    report = sv.verify(expr)
    assert report.internal_plan is not None
    return written_plan(report.internal_plan)


@pytest.mark.parametrize("dialect", [DUCKDB, SPARK, snowflake_param()])
@pytest.mark.parametrize("case", SORTED, ids=list(SORTED))
def test_a_sorted_root_numbers_no_rows_under_a_multiset(case, dialect):
    """Under `rows="multiset"` a root sort, or a top-N, sorts the result by its
    own keys and numbers no rows, in every dialect (#2186, ruling 217 S3)."""
    sql = to_sql(_sorted_plan(SORTED[case][0]), dialect, rows="multiset")
    assert "ROW_NUMBER" not in sql.upper()


@pytest.mark.parametrize("case", SORTED, ids=list(SORTED))
def test_a_sorted_root_sorts_by_its_keys_under_a_multiset(case):
    """Ties stay open, so on DuckDB the rows are the sequence run's up to ties."""
    expr, key = SORTED[case]
    plan = _sorted_plan(expr)
    import duckdb

    con = duckdb.connect()
    con.register("rows", ROWS)
    con.execute("CREATE TABLE t AS SELECT * FROM rows")
    multiset = con.execute(to_sql(plan, DUCKDB, rows="multiset")).fetchall()
    sequence = con.execute(to_sql(plan, DUCKDB, rows="sequence")).fetchall()
    if case != "top-n":  # a top-N keeps any of its ties
        assert sorted(multiset) == sorted(sequence)
    assert [r[key] for r in multiset] == [r[key] for r in sequence]  # ties may differ
