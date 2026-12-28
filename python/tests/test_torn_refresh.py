"""A refresh stopped part-way leaves nothing half done (#6089, #5696): what the
job keeps in memory counts as done only once the step it describes is through, an
interrupt in the way back included. Else the node starts over from its sink."""

from __future__ import annotations

import shutil
import sys
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from types import CodeType
from typing import Any

import ibis
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from ibis import _

import sverify as sv
from _interrupts import interrupted
from sverify import engine, incremental
from sverify._quarantine import row_failures
from sverify._scan import Scan
from sverify._weighted import ChangeLog
from sverify.errors import PostconditionError, PreconditionError
from sverify.incremental import content_digest
from sverify.io import Changes, DeltaSink, DeltaSource, Sink, StaticSource, _sink, from_query
from sverify.nodes import SinkKept
from sverify.report import violating_rows, violations

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

T0 = datetime(2026, 11, 3)
ENGINES = ["duckdb", "polars"]
HOURS = {
    "samples": [
        sv.arrives_within("ts", timedelta(hours=2)),
        _.ts >= datetime(2000, 1, 1),
        _.ts < datetime(2100, 1, 1),
        _.cpu < 1000,
    ]
}


def kv(rows: list[tuple[int, int]]) -> pa.Table:
    ks, vs = [k for k, _v in rows], [v for _k, v in rows]
    return pa.table({"k": pa.array(ks, pa.int64()), "v": pa.array(vs, pa.int64())})


def samples(rows: list[tuple[int, int]]) -> pa.Table:
    ts = pa.array([T0 + timedelta(hours=h) for h, _c in rows], pa.timestamp("us"))
    return pa.table({"ts": ts, "cpu": pa.array([c for _h, c in rows], pa.int64())})


@sv.transform()
def kept(t):
    return t.filter(_.v > 0)


@sv.transform()
def sums(t):
    return t.group_by("k").agg(s=_.v.sum(), m=_.v.max())


@sv.transform(requires={"t": [_.v > 0]}, on_violation="quarantine")
def positive(t):
    return t.group_by("k").agg(s=_.v.sum())


@sv.transform(requires=HOURS)
def hourly(samples):
    return samples.group_by(samples.ts.truncate("h").name("bucket")).agg(n=samples.count())


def stored(path: Any) -> list[tuple]:
    return sorted(tuple(r.values()) for r in DeltaTable(path).to_pyarrow_table().to_pylist())


def shown(node: Any) -> list[tuple]:
    return sorted(tuple(r.values()) for r in node.to_arrow().to_pylist())


def view_of(node: Any) -> Any:
    return node._stage.view


def interrupted_at(monkeypatch: pytest.MonkeyPatch, nth: int, refresh: Callable[[], Any]) -> bool:
    """`refresh`, interrupted as the `nth` table is put in place; False where
    it puts fewer."""
    calls, real = [0], incremental.put_table

    def put(*a: Any) -> None:
        calls[0] += 1
        if calls[0] == nth:
            raise KeyboardInterrupt
        real(*a)

    with monkeypatch.context() as m:
        m.setattr(incremental, "put_table", put)
        try:
            refresh()
        except KeyboardInterrupt:
            return True
    return False


def lines_of(
    names: set[str],
    nth: int,
    refresh: Callable[[], Any],
    fails: bool = False,
    module: Any = incremental,
) -> bool:
    """`refresh`, interrupted before the `nth` line that `module`'s
    functions `names` run; False where they run fewer. With `fails`, the end
    of its commit raises an `OSError`, so that it goes back."""
    at = [0]

    def in_file(frame: Any, event: str, arg: object) -> Any:
        ours = frame.f_code.co_filename == module.__file__
        return on_line if ours and frame.f_code.co_name in names else None

    def on_line(frame: Any, event: str, arg: object) -> Any:
        if event == "line":
            at[0] += 1
            if at[0] == nth:
                raise KeyboardInterrupt  # Python traces no further after it
        return on_line

    def pin(*_a: object) -> None:
        raise OSError("the engine failed")

    with pytest.MonkeyPatch.context() as m:
        if fails:
            m.setattr(incremental.Pipeline, "_pin_digest", pin)
        before = sys.gettrace()
        sys.settrace(in_file)
        try:
            refresh()
        except KeyboardInterrupt:
            return True
        except OSError:
            return False
        finally:
            sys.settrace(before)
    return False


@pytest.mark.parametrize("engine", ENGINES)
def test_a_source_created_again_is_never_read_as_it_was(tmp_path, monkeypatch, engine):
    """An interrupt as a source's old contents go back left the new version's
    refresh with the old rows, and the retry stored them as the new ones."""
    for nth in range(1, 20):
        src, out = str(tmp_path / f"src{nth}"), str(tmp_path / f"out{nth}")
        write_deltalake(src, kv([(1, 10), (2, 20)]))
        node = kept(DeltaSource(src, name="t")).write(DeltaSink(out))
        node.refresh(engine=engine)
        shutil.rmtree(src)
        write_deltalake(src, kv([(1, 11), (2, 21)]))
        hit = interrupted_at(monkeypatch, nth, lambda node=node: node.refresh(engine=engine))
        node.refresh(engine=engine)
        assert stored(out) == shown(node) == [(1, 11), (2, 21)], nth
        if not hit:
            break
    assert nth > 3


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize(
    ("names", "fails", "step"),
    [
        ({"_at_new", "back", "__exit__"}, False, 1),
        ({"_commit"}, False, 5),
        # The commit fails, and the way back is interrupted.
        ({"back", "__exit__"}, True, 2),
    ],
    ids=["read at the new version", "commit", "way back"],
)
def test_a_batch_is_applied_once_wherever_it_stops(tmp_path, engine, names, fails, step):
    batches = [
        Changes(inserts=kv([(1, 5), (3, 30)]), deletes=kv([(2, 20)])),
        Changes(deletes=kv([(1, 10)])),
    ]
    for nth in range(1, 400, step):
        src = StaticSource(kv([(1, 10), (2, 20)]), name="t")
        out = str(tmp_path / f"out{nth}")
        node = sums(src).write(DeltaSink(out))
        node.refresh(engine=engine)
        src.apply(batches[0])
        refresh = lambda node=node: node.refresh(engine=engine)  # noqa: E731
        hit = lines_of(names, nth, refresh, fails)
        refresh()
        assert stored(out) == shown(node) == [(1, 15, 10), (3, 30, 30)], nth
        src.apply(batches[1])
        refresh()
        assert stored(out) == shown(node) == [(1, 5, 5), (3, 30, 30)], nth
        if not hit:
            break
    assert nth > 5


def test_the_report_says_that_a_torn_node_started_over(tmp_path):
    src = StaticSource(kv([(1, 10)]), name="t")
    node = sums(src).write(DeltaSink(str(tmp_path / "out")))
    node.refresh()
    src.apply(Changes(inserts=kv([(1, 5)])))
    assert lines_of({"back"}, 2, node.refresh, fails=True)
    with pytest.raises(RuntimeError, match="stopped part-way"):
        node.to_arrow()
    started = node.refresh()["out"].started
    assert started is not None and "started over, as the last refresh stopped part-way" in started


def test_a_failed_batch_that_was_put_back_keeps_the_state(tmp_path):
    """Only a way back that doesn't finish costs a new start."""
    src = StaticSource(kv([(1, 10)]), name="t")
    node = sums(src).write(DeltaSink(str(tmp_path / "out")))
    node.refresh()
    stage = node._stage
    src.apply(Changes(inserts=kv([(1, 5)])))
    assert not lines_of(set(), 1, node.refresh, fails=True)
    assert node._stage is stage
    node.refresh()
    assert node._stage is stage and shown(node) == [(1, 15, 10)]


def test_the_rows_set_aside_change_with_the_commit(tmp_path):
    src = StaticSource(kv([(1, 10), (3, -1)]), name="t")
    node = positive(src).write(DeltaSink(str(tmp_path / "out")))
    node.refresh()
    src.apply(Changes(inserts=kv([(4, -4)]), deletes=kv([(3, -1)])))
    aside = lambda: view_of(node).pipeline.quarantined["t"].weighted().column("k").to_pylist()  # noqa: E731
    assert not lines_of(set(), 1, node.refresh, fails=True)
    assert aside() == [3]
    node.refresh()
    assert aside() == [4]


@pytest.mark.parametrize("engine", ENGINES)
def test_a_refused_batch_counts_no_expired_row(tmp_path, engine):
    """The count decides whether a changed node may be computed again (#5696, G16)."""
    src = StaticSource(samples([(0, 1), (1, 1), (9, 1)]), name="samples")
    node = hourly(src).write(DeltaSink(str(tmp_path / "out")))
    node.refresh(engine=engine)
    src.apply(Changes(deletes=samples([(0, 1)]), inserts=samples([(10, 5000)])))
    with pytest.raises(PreconditionError, match="cpu < 1000"):
        node.refresh(engine=engine)
    assert view_of(node).expired_rows == 0
    src.apply(Changes(deletes=samples([(10, 5000)])))
    node.refresh(engine=engine)
    assert view_of(node).expired_rows == 1


def test_refused_rows_of_another_job_change_nothing(tmp_path, monkeypatch):
    """Another job's rows that break a guarantee are refused with the final
    buckets its record names, not without them (#5696, G25)."""
    from dataclasses import replace

    from sverify._weighted import weighted

    src = StaticSource(samples([(0, 1), (1, 1), (2, 1)]), name="samples")
    out = str(tmp_path / "out")
    node = hourly(src).write(DeltaSink(out))
    node.refresh()
    view = view_of(node)
    theirs = {**node.sink._stored().retention, "expired": 4}
    theirs["final_through"] = (T0 + timedelta(hours=20)).isoformat()
    found = node.sink._stored()
    record = replace(found, contract=replace(found.contract, retention=theirs))
    before = view.expired_rows, view.past_retention, dict(view.pipeline.latest), view.rows()

    def refuse(*_a: object) -> None:
        raise PostconditionError("the other job's rows break this job's guarantee")

    with monkeypatch.context() as m:
        m.setattr(view, "_check_resumed", refuse)
        with pytest.raises(PostconditionError):
            view._take(weighted(node.to_arrow().slice(0, 1), 1), record)
    assert before == (
        view.expired_rows,
        view.past_retention,
        dict(view.pipeline.latest),
        view.rows(),
    )
    src.apply(Changes(inserts=samples([(3, 1)])))
    node.refresh()
    assert len(stored(out)) == 4


@pytest.mark.parametrize("engine", ENGINES)
def test_a_retirement_that_stops_is_made_again(tmp_path, monkeypatch, engine):
    """The table went on showing the retired rows (#5696, G29)."""
    src = StaticSource(samples([(0, 1), (1, 1)]), name="samples")
    out = str(tmp_path / "out")
    node = hourly(src).write(DeltaSink(out))
    node.refresh(engine=engine)
    src.apply(Changes(inserts=samples([(9, 1)])))
    calls, real = [0], type(view_of(node))._publish

    def publish(view: Any) -> None:
        if view.retired_through is not None:
            calls[0] += 1
            if calls[0] == 1:
                raise OSError("the engine failed")
        real(view)

    with monkeypatch.context() as m:
        m.setattr(type(view_of(node)), "_publish", publish)
        with pytest.raises(OSError, match="the engine failed"):
            node.refresh(engine=engine)
    assert calls == [1]
    node.refresh(engine=engine)
    assert shown(node) == [(T0 + timedelta(hours=9), 1)]
    assert [n for _t, n in stored(out)] == [1, 1, 1]


class Unread(Sink):
    """A sink of one's own that keeps retired rows and can't be read back."""

    keeps_retired = True

    def __init__(self) -> None:
        super().__init__("unread")
        self.rows: dict[datetime, int] = {}
        self.record: Any = None

    def write(self, change: Any) -> None:
        rows = {} if change.replace else dict(self.rows)
        for r in change.deletes.to_pylist():
            rows.pop(r["bucket"])
        rows.update({r["bucket"]: r["n"] for r in change.inserts.to_pylist()})
        self.rows, self.record = rows, change.contract

    def contract(self, version: int | None = None) -> Any:
        return self.record


def test_a_torn_node_does_not_replace_rows_that_only_its_sink_has():
    """The new state would lack the buckets whose rows the source has expired."""
    src, sink = StaticSource(samples([(0, 1), (1, 1)]), name="samples"), Unread()
    node = hourly(src).write(sink)
    node.refresh()
    src.apply(Changes(inserts=samples([(9, 1)])))
    node.refresh()
    src.apply(Changes(deletes=samples([(0, 1)])))
    node.refresh()
    before = {T0 + timedelta(hours=h): 1 for h in (0, 1, 9)}
    assert sink.rows == before
    src.apply(Changes(inserts=samples([(10, 1)])))
    assert lines_of({"back"}, 2, node.refresh, fails=True)
    for _again in range(2):
        with pytest.raises(SinkKept, match="stopped part-way"):
            node.refresh()
    assert sink.rows == before


@pytest.mark.parametrize("hours", [(8, 9), (0, 1, 9)], ids=["none final", "some final"])
def test_a_torn_node_goes_on_where_its_sinks_record_counts_no_expired_row(hours):
    """#6318: the job stopped at every refresh until it was restarted, though a
    restarted job computes the node again from sources that still have every row."""
    src, sink = StaticSource(samples([(h, 1) for h in hours]), name="samples"), Unread()
    node = hourly(src).write(sink)
    node.refresh()
    assert sink.record.retention["expired"] == 0
    assert (sink.record.retention["final_through"] is None) == (hours == (8, 9))
    src.apply(Changes(inserts=samples([(10, 1)])))
    assert lines_of({"back"}, 2, node.refresh, fails=True)
    node.refresh()
    assert sink.rows == {T0 + timedelta(hours=h): 1 for h in (*hours, 10)}


def test_a_torn_node_stops_where_its_source_forgets_rows():
    """The record counts the expired rows of final buckets, not what a query dropped."""
    held = [samples([(8, 1), (9, 1)])]
    source = from_query(lambda _since: held[0], cursor_on="ts", name="samples")
    sink = Unread()
    node = hourly(source).write(sink)
    node.refresh()
    before = dict(sink.rows)
    held[0] = samples([(10, 1)])
    assert lines_of({"back"}, 2, node.refresh, fails=True)
    with pytest.raises(SinkKept, match="stopped part-way") as stop:
        node.refresh()
    assert "Restart" not in str(stop.value)  # it would replace the rows that the query dropped
    assert sink.rows == before


@sv.transform(requires={"samples": [sv.arrives_within("ts", timedelta(hours=2))]})
def scaled(samples):
    largest = (samples.v * 1e300).max()
    return samples.group_by(samples.ts.truncate("h").name("bucket")).agg(n=largest)


def test_a_fired_check_does_not_replace_rows_that_only_the_sink_has():
    """The node goes on from its state, and takes the corrected batch."""

    def given(*rows: tuple[int, float]) -> pa.Table:
        ts = samples([(h, 1) for h, _v in rows]).select(["ts"])
        return ts.append_column("v", pa.array([v for _h, v in rows]))

    src, sink = StaticSource(given((0, 1.0), (1, 1.0)), name="samples"), Unread()
    node = scaled(src).write(sink)
    for change in (Changes(inserts=given((9, 1.0))), Changes(deletes=given((0, 1.0)))):
        node.refresh()
        src.apply(change)
    node.refresh()
    before = {T0 + timedelta(hours=h): 1e300 for h in (0, 1, 9)}
    assert sink.rows == before
    src.apply(Changes(inserts=given((10, 1e200))))  # past the largest double
    for _again in range(2):
        assert node.refresh().outcome == "held"
    assert sink.rows == before
    src.apply(Changes(deletes=given((10, 1e200)), inserts=given((10, 2.0))))
    assert node.refresh().outcome == "ok"
    assert sink.rows == before | {T0 + timedelta(hours=10): 2e300}


@sv.transform()
def nonempty(t):
    return t.filter(_.n > 0)


@pytest.mark.parametrize("late", [False, True], ids=["retried", "new rows first"])
@pytest.mark.parametrize("engine", ENGINES)
def test_a_sink_stopped_in_its_commit_hands_on_every_row(monkeypatch, engine, late):
    """The next node reads such a sink's rows from memory. An interrupt after
    the write left it the rows of the refresh before, for good."""
    monkeypatch.setenv("SVERIFY_ENGINE", engine)
    src, sink = StaticSource(samples([(0, 1), (1, 1)]), name="samples"), Unread()
    node = nonempty(hourly(src).write(sink))
    node.refresh()
    want = {T0 + timedelta(hours=h): 1 for h in (0, 1)}

    def arrive(hour: int) -> None:
        src.apply(Changes(inserts=samples([(hour - 1, 1), (hour, 1)])))
        for h in (hour - 1, hour):
            bucket = T0 + timedelta(hours=h)
            want[bucket] = want.get(bucket, 0) + 1

    commit, nth, hour = {"_commit", "_wrote", "_keep", "put"}, 0, 9
    while True:
        nth, hour = nth + 1, hour + 1
        arrive(hour)
        stopped = lines_of(commit, nth, node.refresh, module=_sink)
        if late:
            hour += 1
            arrive(hour)
        node.refresh()
        assert sink.rows == want, nth
        assert {r["bucket"]: r["n"] for r in node.to_arrow().to_pylist()} == want, nth
        if not stopped:
            break
    assert nth > 30


def test_rows_kept_in_memory_never_have_the_digest_of_others():
    """An interrupt in `put` left the new rows with the old ones' digest, so a
    job took them for the rows its sink has (#6086)."""
    nth, stopped = 0, True
    while stopped:
        nth += 1
        kept = _sink._Kept("m")
        kept.put(kv([(1, 10)]), None, at=None)  # type: ignore[arg-type]
        assert kept.digest is not None
        put = partial(kept.put, kv([(1, 11)]), None, at=None)  # type: ignore[arg-type]
        stopped = lines_of({"put"}, nth, put, module=_sink)
        assert kept.digest == content_digest(kept._table()), nth
    assert nth > 3


def _queried(db: list[tuple[int, int]]) -> Any:
    def fetch(since: int | None) -> pa.Table:
        return kv([r for r in db if since is None or r[1] > since])

    return from_query(fetch, cursor_on="v", name="t")


def _taken(source: Any) -> tuple:
    return source.latest(), sorted(source.snapshot().table.column("v").to_pylist())


def test_a_cursor_moves_with_its_rows(monkeypatch):
    """A source moved its cursor before it kept the rows, so an interrupt
    between the two lost them for good. Nor may the change log get ahead."""
    db = [(1, 10)]
    src = _queried(db)
    assert _taken(src) == (1, [10])
    db.append((2, 20))
    with monkeypatch.context() as m:

        def stops(*_a: object) -> None:
            raise KeyboardInterrupt

        m.setattr(ChangeLog, "plus", stops)
        with pytest.raises(KeyboardInterrupt):
            src.latest()
    assert _taken(src) == (2, [10, 20])
    assert src.changes(1).changes.inserts.column("v").to_pylist() == [20]


def test_a_step_on_a_change_log_leaves_the_one_before():
    log: ChangeLog[str] = ChangeLog(2)
    one = log.plus(1, "a")
    three = one.plus(2, "b").plus(3, "c")
    assert (log.entries, one.entries) == ([], [(1, "a")])
    assert (three.entries, three.floor) == ([(2, "b"), (3, "c")], 1)
    assert (three.emptied(4).entries, three.emptied(4).floor) == ([], 4)
    assert three.emptied(4).readers is log.readers


def _held(con: sv.Connection, name: str) -> list[int]:
    """The column `v` of table `name`, read through Ibis from the engine."""
    return sorted(con.table(name).execute()["v"])


@pytest.mark.parametrize("old, new", [("rows", "files"), ("files", "rows"), ("files", "files")])
def test_an_interrupted_put_leaves_one_of_the_two_tables(tmp_path, old, new):
    """The connection dropped the table before it held the new one, so an
    interrupt between the two lost it and every retry failed (#6151)."""
    duckdb_engine = pytest.importorskip("sverify_duckdb.engine")
    duckdb_scan = pytest.importorskip("sverify_duckdb.scan")

    def table(kind: str, v: int) -> Any:
        if kind == "rows":
            return kv([(1, v)])
        path = tmp_path / f"{v}.parquet"
        pq.write_table(kv([(1, v)]), path)
        return Scan(files=(str(path),), schema=kv([]).schema)

    names = {"put", "_replace", "drop", "_attach", "attach_scan"}
    for module in (engine, duckdb_engine, *([duckdb_scan] if "files" in (old, new) else [])):
        nth, stopped = 0, True
        while stopped:
            nth += 1
            con = sv.connect("duckdb")
            con.put("t", table(old, 1))
            assert _held(con, "t") == [1]
            stopped = lines_of(names, nth, partial(con.put, "t", table(new, 2)), module=module)
            assert _held(con, "t") in ([1], [2]), (module, nth)
            for again in (table(new, 3), table(old, 4)):
                con.put("t", again)
            assert _held(con, "t") == [4], (module, nth)
        assert nth > 2


class _Stops:
    """A DuckDB connection whose queries are interrupted before `fetchall`."""

    def __init__(self, db: Any):
        self.db, self.results = db, []

    def __getattr__(self, name: str) -> Any:
        return getattr(self.db, name)

    def _query(self, run: Callable[..., Any], *args: Any) -> Any:
        self.results.append(run(*args))
        return self

    def sql(self, *args: Any) -> Any:
        return self._query(self.db.sql, *args)

    def execute(self, *args: Any) -> Any:
        return self._query(self.db.execute, *args)

    def fetchall(self) -> None:
        raise KeyboardInterrupt


def test_an_interrupted_query_leaves_the_connection_free(tmp_path):
    """Its open result made DuckDB refuse every later `register` (#6151)."""
    duckdb = pytest.importorskip("duckdb")
    from sverify_duckdb.engine import _check_calendar
    from sverify_duckdb.scan import scan_sql

    path = tmp_path / "t.parquet"
    pq.write_table(kv([(1, 1)]), path)
    db = duckdb.connect()
    db.execute("CREATE TABLE days AS SELECT DATE '2026-01-01' AS d")
    scan = Scan(files=(str(path),), schema=kv([]).schema)
    for query in (
        lambda c: scan_sql(scan, c, "", ""),
        lambda c: _check_calendar(c, "days", [("d", "dates")]),
    ):
        with pytest.raises(KeyboardInterrupt):
            query(_Stops(db))
        db.register("next", kv([(1, 1)]))
        db.unregister("next")


def in_sverify(*names: str) -> Callable[[CodeType], bool]:
    """Whether a code object is one of sverify's functions `names`."""
    # The package's folder: the checkout can lie in a folder named sverify too.
    return lambda code: (
        code.co_name in names and Path(code.co_filename).parent.name.startswith("sverify")
    )


@pytest.mark.parametrize("check", ["row_failures", "violations", "violating_rows"])
def test_an_interrupted_text_condition_leaves_the_connection_free(check):
    """Its query runs on the job's own connection, or for `violations` on that
    of a table's own Ibis backend. The user saw DuckDB's error in place of
    their Ctrl-C, and every later `register` failed (#6151)."""
    pytest.importorskip("duckdb")
    rows = kv([(1, 1), (2, -1)])
    con = sv.connect("duckdb")
    con.put("t", rows)
    own = ibis.duckdb.connect()
    own.con.register("t", rows)
    backend, run = {
        "row_failures": (con._ibis, lambda: row_failures(con, rows, ["v > 0"])),
        "violations": (own, lambda: violations(own.table("t"), "v > 0")),
        "violating_rows": (con._ibis, lambda: violating_rows(con.table("t"), "v > 0")),
    }[check]
    ours = in_sverify(check, "read_raw", "raw_rows", "read", "<lambda>")
    nth, stopped = 0, True
    while stopped:
        nth += 1
        stopped = interrupted(nth, run, ours)
        backend.con.register("next", rows)
        backend.con.unregister("next")
        assert run(), nth
    assert nth > 10


def test_a_failed_text_condition_shows_the_error_of_a_backend_without_a_con():
    """Ibis's BigQuery and PySpark backends have none."""

    class Backend:
        def raw_sql(self, sql: str) -> Any:
            raise ValueError(f"no such column: {sql}")

    with pytest.raises(ValueError, match="no such column: v > 0"):
        engine.read_raw(Backend(), "v > 0", list)


def test_an_interrupted_first_ibis_query_leaves_no_table_out(tmp_path):
    """A connection for another engine makes its Ibis backend on first need.
    Stopped among the tables, it left the others out until each was put again."""
    pytest.importorskip("duckdb")
    from sverify_duckdb.engine import IbisTables

    path = str(tmp_path / "t.parquet")
    rows = kv([(1, 1), (2, -1)])
    pq.write_table(rows, path)
    nth, stopped = 0, True
    while stopped:
        nth += 1
        tables = IbisTables()
        # As a table of files put before the backend was needed.
        tables._tables = {"a": rows, "files": Scan((path,), rows.schema), "b": rows}
        stopped = interrupted(
            nth, partial(getattr, tables, "backend"), in_sverify("backend", "_attach")
        )
        for name in ("a", "files", "b"):
            assert tables.backend.raw_sql(f"SELECT count(*) FROM {name}").fetchall() == [(2,)], nth
            tables.drop(name)
            tables.put(name, rows)
        assert tables.backend.table("files").count().to_pyarrow().as_py() == 2
    assert nth > 5
