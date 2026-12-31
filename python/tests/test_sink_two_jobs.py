"""Two jobs that refresh one node on the same source versions (#5217): the second
skips its write, and its own rows may differ from the stored ones in a double
`SUM`, which each engine adds in an order of its own."""

from __future__ import annotations

import shutil
import warnings
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED

pytest.importorskip("deltalake")

from deltalake import DeltaTable, write_deltalake
from ibis import _

from sverify.errors import SverifyError, UnsupportedError
from sverify.incremental import AuditError, IncrementalView, ResumeRefused
from sverify.io import DeltaSink, DeltaSource, Sink

REQUIRES = [_.x.between(-1e17, 1e17), sv.max_rows(1000)]


@sv.transform(requires={"t": REQUIRES})
def tops(t):
    """The MAX keeps the SUM from the store's exact state, and with the filters
    every column is nullable, so no NOT NULL check of the table stops a wrong row."""
    return t.group_by("g").aggregate(s=t.x.sum(where=t.keep > 0), top=t.x.max(where=t.keep > 0))


class Backwards(DeltaSource):
    """The same table, its rows read last to first, as another job's threads may."""

    def _native(self, version=None):
        return None

    def snapshot(self, version=None):
        snap = super().snapshot(version)
        rows = snap.table
        return replace(snap, table=rows.take(list(reversed(range(rows.num_rows)))))


class OneStepOff(DeltaSource):
    """The same table, each 0.5 read as a hair more but in group 1, so that every other
    sum differs, as adding in another order can make it. How an engine adds is chance:
    with three threads, Polars gave both jobs equal sums in 60 of 60 groups."""

    def _native(self, version=None):
        return None

    def snapshot(self, version=None):
        snap = super().snapshot(version)
        x = [
            r["x"] + 2**-52 if r["x"] == 0.5 and r["g"] != 1 else r["x"]
            for r in snap.table.to_pylist()
        ]
        at = snap.table.schema.get_field_index("x")
        return replace(snap, table=snap.table.set_column(at, "x", pa.array(x, pa.float64())))


def _put(tmp_path, rows):
    table = pa.table(
        {
            "g": pa.array([g for g, _x in rows], pa.int64()),
            "x": pa.array([x for _g, x in rows], pa.float64()),
            "keep": pa.array([1] * len(rows), pa.int64()),
        }
    )
    feed = {"delta.enableChangeDataFeed": "true"}
    write_deltalake(str(tmp_path / "t"), table, mode="append", configuration=feed)


@pytest.fixture(params=["delta", "iceberg"])
def out(request, tmp_path):
    """A function that opens the sink, and one that reads its rows."""
    if request.param == "delta":
        path = str(tmp_path / "out")
        return lambda: DeltaSink(path), lambda: DeltaTable(path).to_pyarrow_table()
    sql = pytest.importorskip("pyiceberg.catalog.sql")
    from sverify.io import IcebergSink

    db = f"sqlite:///{tmp_path}/catalog.db"
    catalog = sql.SqlCatalog("test", uri=db, warehouse=f"file://{tmp_path}/warehouse")
    catalog.create_namespace("db")
    return (
        lambda: IcebergSink(catalog, "db.out"),
        lambda: catalog.load_table("db.out").scan().to_arrow(),
    )


def _job(tmp_path, out, source=DeltaSource, node=None):
    return (node or tops)(source(str(tmp_path / "t"), name="t")).write(out[0]())


def _rows(out):
    return sorted((r["g"], r["s"], r["top"]) for r in out[1]().to_pylist())


def _own(job):
    assert job._stage is not None
    return sorted(job._stage.view.rows())


def _race(tmp_path, out, monkeypatch, second, node=None):
    """`second` computes its rows, then another job commits the same epoch first."""
    kind = type(second.sink)
    commit, raced = kind._commit, []

    def racing(self):
        if not raced:
            raced.append(_own(second))
            _job(tmp_path, out, node=node).refresh()
        return commit(self)

    monkeypatch.setattr(kind, "_commit", racing)
    write = second.refresh().nodes[0].write
    monkeypatch.setattr(kind, "_commit", commit)
    assert write is not None and write.mode == "skipped"
    return raced[0]


NEAR = [(1, 1.0), (1, 1e16), (1, -1e16), (2, 5.0)]


def test_a_skipped_job_takes_the_rows_the_other_one_stored(tmp_path, out, monkeypatch):
    _put(tmp_path, NEAR)
    late = _job(tmp_path, out, Backwards)
    computed = _race(tmp_path, out, monkeypatch, late)
    assert computed != _rows(out), "the two jobs must differ in a sum"
    assert _own(late) == _rows(out)
    assert late.refresh().nodes[0].write.mode == "skipped"

    _put(tmp_path, [(1, 2.0), (3, 7.0)])
    write = late.refresh().nodes[0].write
    assert write is not None and write.mode != "overwrite"
    assert [g for g, *_ in _rows(out)] == [1, 2, 3]
    assert _rows(out) == _own(late)


def test_a_restart_after_the_skip_goes_on(tmp_path, out, monkeypatch):
    _put(tmp_path, NEAR)
    _race(tmp_path, out, monkeypatch, _job(tmp_path, out, Backwards))
    _put(tmp_path, [(1, 2.0), (3, 7.0)])
    again = _job(tmp_path, out, Backwards)
    again.refresh()
    assert [g for g, *_ in _rows(out)] == [1, 2, 3]
    assert _rows(out) == _own(again)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("batch_first", [False, True], ids=["retried", "moved on"])
@pytest.mark.parametrize("landed", [False, True], ids=["another job's", "its own"])
@pytest.mark.parametrize("changed", [1, 2], ids=["same row", "other row"])
def test_a_commit_after_a_failed_write_may_be_another_jobs(
    tmp_path, out, monkeypatch, changed, landed, batch_first, engine
):
    """The sink holds the state of the write that raised (#5896). The job reads whose
    commit that is (#5972): from its own it goes on, and another job's rows differ. The
    next batch changes a group whose row is the same in both, or one that isn't."""
    # These add up exactly in any order, for both jobs.
    groups = range(1, 6)
    _put(tmp_path, [(g, x) for x in (1.0, 0.5, 0.25) for g in groups])
    late = _job(tmp_path, out, OneStepOff)
    kind = type(late.sink)
    write = kind.write

    def failing(self, change):
        if landed:
            write(self, change)
        raise OSError("the store is down")

    with monkeypatch.context() as m, pytest.raises(OSError, match="store is down"):
        m.setattr(kind, "write", failing)
        late.refresh(engine=engine)
    if not landed:
        _job(tmp_path, out).refresh(engine=engine)
        pairs = list(zip(_own(late), _rows(out), strict=True))
        assert [a[0] for a, b in pairs if a[1] != b[1]] == [2, 3, 4, 5]
        assert all(a[2] == b[2] for a, b in pairs)
    if not batch_first:
        assert late.refresh(engine=engine).nodes[0].write.mode == "skipped"
        assert _own(late) == _rows(out)
    for g in (6, 7):
        _put(tmp_path, [(changed, 2.0), (g, 7.0)])
        mode = late.refresh(engine=engine).nodes[0].write.mode
        assert mode != "overwrite" or not landed
        assert [k for k, *_ in _rows(out)] == list(range(1, g + 1))
        assert _rows(out) == _own(late)
    assert late.refresh(engine=engine).nodes[0].write.mode == "skipped"


@sv.transform(requires={"t": REQUIRES})
def sums(t):
    return t.group_by("g").aggregate(s=t.x.sum(), a=t.x.mean())


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_sum_alone_is_the_same_in_both_jobs(tmp_path, out, monkeypatch, engine):
    """Without a MIN or MAX beside it, sverify keeps the exact sum, so another job's commit
    has the rows of the write that raised, and the next change goes on from it (#5896)."""
    _put(tmp_path, [(g, x) for x in (1.0, 1e16, -1e16) for g in range(1, 61)])
    late = _job(tmp_path, out, Backwards, sums)

    def failing(self, change):
        raise OSError("the store is down")

    with monkeypatch.context() as m, pytest.raises(OSError, match="store is down"):
        m.setattr(type(late.sink), "write", failing)
        late.refresh(engine=engine)
    _job(tmp_path, out, node=sums).refresh(engine=engine)

    def held():
        return sorted((r["g"], r["s"], r["a"]) for r in out[1]().to_pylist())

    assert held() == _own(late)
    _put(tmp_path, [(1, 2.0), (61, 7.0)])
    write = late.refresh(engine=engine).nodes[0].write
    assert write is not None and write.mode != "overwrite"
    assert held() == _own(late) and len(held()) == 61


def test_two_jobs_that_go_on_in_turn_keep_one_row_per_group(tmp_path, out, monkeypatch):
    _put(tmp_path, NEAR)
    late, first = _job(tmp_path, out, Backwards), _job(tmp_path, out)
    _race(tmp_path, out, monkeypatch, late)
    for epoch in range(4):
        _put(tmp_path, [(1, 1.0), (2, 1.0), (10 + epoch, 1.0)])
        for job in (late, first) if epoch % 2 else (first, late):
            job.refresh()
            assert _rows(out) == _own(job)
    # A last batch cancels the large values, so every order adds up the same.
    _put(tmp_path, [(1, 0.0)])
    late.refresh()
    fresh = tops(DeltaSource(str(tmp_path / "t"), name="t"))
    fresh.refresh()
    held, want = _rows(out), _own(fresh)
    assert [(g, top) for g, _s, top in held] == [(g, top) for g, _s, top in want]
    # Group 1's sum may differ by the order of 1e16 and -1e16, the others not.
    assert held[1:] == want[1:]


@sv.transform(requires={"t": REQUIRES})
def counted(t):
    """A count is never NULL: there the wrong delete raised at every refresh."""
    return t.group_by("g").aggregate(s=t.x.sum(), top=t.x.max(), n=t.count())


def test_a_not_null_column_does_not_stop_the_job(tmp_path, out, monkeypatch):
    _put(tmp_path, NEAR)
    late = _job(tmp_path, out, Backwards, counted)
    _race(tmp_path, out, monkeypatch, late, counted)
    for _i in range(2):
        _put(tmp_path, [(1, 2.0), (3, 7.0)])
        late.refresh()
        assert [g for g, *_ in _rows(out)] == [1, 2, 3]


def test_final_buckets_stay_after_the_skip(tmp_path, monkeypatch):
    """The job goes on from the other one's rows, and the buckets that the
    source then expires stay in the sink, once each."""
    start = datetime(2026, 1, 1)
    path = str(tmp_path / "out")
    out = lambda: DeltaSink(path), lambda: DeltaTable(path).to_pyarrow_table()

    def put(rows):
        ts = pa.array([start + timedelta(hours=h) for h, _x in rows], pa.timestamp("us"))
        x = pa.array([x for _h, x in rows], pa.float64())
        feed = {"delta.enableChangeDataFeed": "true"}
        table = pa.table({"ts": ts, "x": x})
        write_deltalake(str(tmp_path / "t"), table, mode="append", configuration=feed)

    late_by = sv.arrives_within("ts", timedelta(hours=2))

    @sv.transform(requires={"t": [*REQUIRES, late_by]})
    def hourly(t):
        by = t.group_by(t.ts.truncate("h").name("hour"))
        return by.aggregate(s=t.x.sum(), top=t.x.max())

    def held():
        return sorted((r["hour"].hour, r["s"]) for r in out[1]().to_pylist())

    put([(0, 1.0), (0, 1e16), (0, -1e16), *((h, 1.0) for h in range(1, 6))])
    late = _job(tmp_path, out, Backwards, hourly)
    _race(tmp_path, out, monkeypatch, late, hourly)
    before = held()
    DeltaTable(str(tmp_path / "t")).delete(f"ts < '{start + timedelta(hours=2)}'")
    late.refresh()
    assert held() == before
    put([(6, 1.0)])
    late.refresh()
    assert held() == [*before, (6, 1.0)]


def test_rows_that_break_a_guarantee_are_not_taken(tmp_path, out, monkeypatch):
    """The job keeps its own rows, so each refresh checks and raises again."""
    _put(tmp_path, NEAR)
    late = _job(tmp_path, out, Backwards)
    checked = []

    def refuse(self, stored):
        checked.append(stored.location)
        raise ResumeRefused("a stored row breaks a guarantee")

    monkeypatch.setattr(IncrementalView, "_check_resumed", refuse)
    with pytest.raises(ResumeRefused):
        _race(tmp_path, out, monkeypatch, late)
    held = _rows(out)
    for tries in (2, 3):
        with pytest.raises(ResumeRefused):
            late.refresh()
        assert len(checked) == tries
        assert _own(late) != held and _rows(out) == held


def test_an_audit_after_the_skip_names_the_other_job(tmp_path, out, monkeypatch):
    _put(tmp_path, NEAR)
    late = _job(tmp_path, out, Backwards)
    _race(tmp_path, out, monkeypatch, late)
    # 1 + 1e16 - 1e16 is 1 or 0 by the order, and both are what the view gives
    # (ruling 545). Further apart than the threshold allows, the audit tells.
    late.refresh(audit=True)
    monkeypatch.setattr(IncrementalView, "_largest", lambda self, cs, _: dict.fromkeys(cs, 0.0))
    with pytest.raises(AuditError, match="rows that another job stored"):
        late.refresh(audit=True)


class Unread(Sink):
    """A sink of one's own that keeps retired rows and has no `source()`:
    `held` has its rows by hour, its record and how each write came."""

    keeps_retired = True

    def __init__(self, held):
        super().__init__("unread")
        self.held = held

    def write(self, change):
        self.held["modes"].append("replace" if change.replace else "change")
        rows = {} if change.replace else dict(self.held["rows"])
        for r in change.deletes.to_pylist():
            rows.pop(r["hour"])
        rows.update({r["hour"]: r["n"] for r in change.inserts.to_pylist()})
        self.held.update(rows=rows, record=change.contract)

    def contract(self, version=None):
        return self.held["record"]


def test_a_sink_that_cannot_be_read_keeps_its_retired_rows(tmp_path):
    """After a restart the process doesn't know its rows, and a replacement
    would drop the buckets whose rows the source has expired."""
    start = datetime(2026, 1, 1)
    path = str(tmp_path / "s")
    held: dict[str, Any] = {"rows": {}, "record": None, "modes": []}

    def put(hours):
        ts = pa.array([start + timedelta(hours=h) for h in hours], pa.timestamp("us"))
        feed = {"delta.enableChangeDataFeed": "true"}
        write_deltalake(path, pa.table({"ts": ts}), mode="append", configuration=feed)

    @sv.transform(requires={"s": [sv.arrives_within("ts", timedelta(hours=2))]})
    def hourly(s):
        return s.group_by(s.ts.truncate("h").name("hour")).aggregate(n=s.count())

    def job():
        return hourly(DeltaSource(path, name="s")).write(Unread(held))

    put(range(7))
    running = job()
    running.refresh()
    DeltaTable(path).delete(f"ts < '{start + timedelta(hours=2)}'")
    running.refresh()
    assert len(held["rows"]) == 7
    restarted = job()
    restarted.refresh()
    put([7])
    restarted.refresh()
    assert [h.hour for h in sorted(held["rows"])] == list(range(8)), held["modes"]


def test_the_shipped_sinks_do_not_warn(tmp_path, out):
    _put(tmp_path, NEAR)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        _job(tmp_path, out).refresh()
    assert not [w for w in caught if "may leave a row in it twice" in str(w.message)]


@sv.transform(requires={"t": REQUIRES})
def tops_in_sql(t):
    """`tops`, written in SQL: an Ibis expression with one opaque step."""
    return sv.sql(
        "SELECT g, sum(x) FILTER (WHERE keep > 0) AS s, max(x) FILTER (WHERE keep > 0) AS top "
        "FROM t GROUP BY g",
        tables={"t": t},
    )


class ByGroup(Unread):
    """`Unread` over `tops`: `held` has its rows with their copies."""

    def write(self, change):
        def rows(table):
            return Counter((r["g"], r["s"], r["top"]) for r in table.to_pylist())

        kept = Counter() if change.replace else self.held["rows"] - rows(change.deletes)
        self.held.update(rows=kept + rows(change.inserts), record=change.contract)


def _by_group(tmp_path, held, node, sink=ByGroup):
    return node(DeltaSource(str(tmp_path / "t"), name="t")).write(sink(held))


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("node", [tops, tops_in_sql])
def test_a_sink_that_could_hold_a_row_twice_is_refused(tmp_path, node, engine):
    """#5222: a restart adds the doubles in another order, and can't read which sum the sink
    has, so its delete meets no row and the group is there twice."""
    _put(tmp_path, NEAR)
    held: dict[str, Any] = {"rows": Counter(), "record": None}
    job = _by_group(tmp_path, held, node)
    for _i in range(2):
        with pytest.raises(UnsupportedError, match=r"in it twice.*source\(\).*writes_atomically"):
            job.refresh(engine=engine)
    assert held == {"rows": Counter(), "record": None}


SUM = "sum(x) FILTER (WHERE keep > 0)"


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("columns", ["g, keep AS s, keep AS top", "g, x AS s, x AS top"])
def test_a_step_in_sql_whose_rows_cannot_vary_goes_on(tmp_path, columns, engine):
    """`reruns_vary` holds for any SQL over a table with doubles; these only copy them."""
    _put(tmp_path, NEAR)
    held: dict[str, Any] = {"rows": Counter(), "record": None}

    @sv.transform(requires={"t": REQUIRES})
    def copied(t):
        return sv.sql(f"SELECT {columns} FROM t", tables={"t": t})

    _by_group(tmp_path, held, copied).refresh(engine=engine)
    assert held["rows"].total() == len(NEAR)


def _summed(t):
    kept = t.keep > 0
    return t.group_by("g").aggregate(s=t.x.sum(where=kept), top=t.x.max(where=kept))


def _bounded(kind):
    return f"SELECT g, CAST(least(9, greatest(-9, {SUM})) AS {kind}) AS s FROM t GROUP BY g"


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize(
    "query",
    [
        lambda t: _summed(t).select("g", s=_.s.clip(-9, 9).cast("int64")),
        _bounded("BIGINT"),
        _bounded("DECIMAL(9, 2)"),
        lambda t: _summed(t).select("g", s=(_.s > 0.5).ifelse(1, 0)),
        lambda t: _summed(t).select("g", "top", s=ibis.array([_.s])),
        f"SELECT g, [{SUM}] AS s, max(x) AS top FROM t GROUP BY g",
        lambda t: _summed(t).select("g", "top", s=_.s.cast("string")),
        f"SELECT g, CAST({SUM} AS VARCHAR) AS s, max(x) AS top FROM t GROUP BY g",
    ],
    ids=["integer", "integer in SQL", "decimal", "case", "list", "list in SQL", "text", "text SQL"],
)
def test_a_varying_sum_in_no_double_column_is_refused_before_the_sink(tmp_path, query, engine):
    """`_rounded` names double columns only, so nothing else may bring a rounded sum to a
    sink (ruling 654, A3)."""
    _put(tmp_path, NEAR)

    @sv.transform(requires={"t": [*REQUIRES, sv.max_rows(1000)]})
    def node(t):
        return sv.sql(query, tables={"t": t}) if isinstance(query, str) else query(t)

    held: dict[str, Any] = {"rows": Counter(), "record": None}
    with pytest.raises(SverifyError, match="a rerun must give|unsupported cast") as refused:
        _by_group(tmp_path, held, node).refresh(engine=engine)
    assert "in it twice" not in str(refused.value)
    assert held == {"rows": Counter(), "record": None}


def test_such_a_sink_stored_before_the_refusal_is_left_as_it_is(tmp_path, monkeypatch):
    """0.12 and 0.13.0 wrote it and warned."""
    _put(tmp_path, NEAR)
    held: dict[str, Any] = {"rows": Counter(), "record": None}
    with monkeypatch.context() as earlier:
        earlier.setattr(IncrementalView, "stored_rows_vary", False)
        _by_group(tmp_path, held, tops).refresh()
    before = dict(held)
    assert len(before["rows"]) == 2
    _put(tmp_path, [(1, 2.0)])
    with pytest.raises(UnsupportedError, match="in it twice"):
        _by_group(tmp_path, held, tops).refresh()
    assert held == before


def test_a_sink_that_reads_back_or_a_node_with_exact_sums_goes_on(tmp_path):
    _put(tmp_path, NEAR)

    class Readable(ByGroup):
        writes_atomically = True

        def write(self, change):
            self.held["record"] = change.contract

        def source(self):
            return DeltaSource(str(tmp_path / "t"))

    @sv.transform(requires={"t": REQUIRES})
    def exact(t):
        return t.group_by("g").aggregate(s=t.x.sum(), top=t.count())

    for node, sink in ((tops, Readable), (exact, ByGroup)):
        held: dict[str, Any] = {"rows": Counter(), "record": None}
        _by_group(tmp_path, held, node, sink).refresh()
        assert held["record"] is not None
    _put(tmp_path, [(1, 2.0)])
    _by_group(tmp_path, held, exact).refresh()
    assert sorted(held["rows"].elements()) == [(1, 3.0, 4), (2, 5.0, 1)]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("quiet", [False, True], ids=["moved on", "a quiet refresh first"])
def test_another_jobs_commit_of_the_same_state_is_not_its_own(tmp_path, out, quiet, engine):
    """#5972: no write fails. The other job replaces rows that a third party
    deleted, at the versions of this job's commit and with other sums."""
    _put(tmp_path, [(g, x) for x in (1.0, 0.5, 0.25) for g in (1, 2, 3)])
    first, other = _job(tmp_path, out, OneStepOff), _job(tmp_path, out)
    first.refresh(engine=engine)
    before = _rows(out)
    sink = out[0]()
    table = DeltaTable(sink.uri) if isinstance(sink, DeltaSink) else sink._open()
    table.delete("g = 3")
    other.refresh(engine=engine)
    assert _rows(out) != before, "the two jobs must differ in a sum"
    if quiet:
        first.refresh(engine=engine)
        assert _own(first) == _rows(out)
    _put(tmp_path, [(2, 2.0), (4, 7.0)])
    first.refresh(engine=engine)
    assert [g for g, *_ in _rows(out)] == [1, 2, 3, 4]
    assert _rows(out) == _own(first)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_table_created_again_at_the_same_version_is_another_state(tmp_path, out, engine):
    """#5731: the first job wrote its change onto the rows that the other job had
    computed from the new table, so a row was in the sink twice."""
    kept = sv.transform()(lambda t: t.select("g", "x"))

    def rows():
        return sorted((r["g"], r["x"]) for r in out[1]().to_pylist())

    _put(tmp_path, [(1, 10.0)])
    first, other = (_job(tmp_path, out, node=kept) for _job_no in range(2))
    first.refresh(engine=engine)
    shutil.rmtree(tmp_path / "t")
    _put(tmp_path, [(1, 20.0)])
    other.refresh(engine=engine)
    assert rows() == [(1, 20.0)]
    _put(tmp_path, [(2, 30.0)])
    for _again in range(2):
        first.refresh(engine=engine)
        assert rows() == [(1, 20.0), (2, 30.0)]


def test_a_job_knows_its_rows_after_maintenance(tmp_path, out):
    """Maintenance records the write's contract and id again, in a commit of its own."""
    _put(tmp_path, NEAR)
    job = _job(tmp_path, out)
    job.refresh()
    for restart in (False, True):
        _put(tmp_path, [(3, 7.0)])
        job.refresh()
        out[0]().maintain()
        again = _job(tmp_path, out) if restart else job
        _put(tmp_path, [(4, 7.0)])
        assert again.refresh().nodes[0].write.mode != "overwrite"
        assert _rows(out) == _own(again)


@pytest.mark.parametrize("batch", [False, True], ids=["to its state", "past it"])
def test_a_job_that_catches_up_has_the_rows_of_the_sink(tmp_path, out, batch):
    """The other job's record is ahead (ruling 571): this one reads its rows where
    it comes to the same state, and replaces them where it goes past it."""
    _put(tmp_path, [(2, 5.0)])
    late, ahead = _job(tmp_path, out, Backwards), _job(tmp_path, out)
    late.refresh()
    _put(tmp_path, NEAR[:3])
    ahead.refresh()
    if batch:
        _put(tmp_path, [(1, 2.0)])
    mode = late.refresh().nodes[0].write.mode
    assert mode == ("overwrite" if batch else "skipped")
    assert _own(late) == _rows(out)
    _put(tmp_path, [(1, 4.0), (3, 7.0)])
    assert late.refresh().nodes[0].write.mode != "overwrite"
    assert [g for g, *_ in _rows(out)] == [1, 2, 3]
    assert _own(late) == _rows(out)
