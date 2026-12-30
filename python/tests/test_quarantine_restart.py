"""A restart keeps the rows that only the quarantine table has: its source no
longer returns them, and nobody deleted them."""

from __future__ import annotations

import contextlib
import shutil
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED
from sverify import _quarantine
from sverify.errors import PostconditionError, PreconditionError, SinkKept, UnsupportedError
from sverify.io import (
    Batch,
    DeltaSink,
    DeltaSource,
    IcebergSink,
    Source,
    StaticSource,
    from_files,
    from_frame,
    from_query,
)

SCHEMA = pa.schema([("n", pa.int64()), ("id", pa.int64()), ("v", pa.int64())])
Row = tuple[int, int, int | None]


class Lake:
    """`t`, a source that forgets rows, and a node over it that sets rows aside."""

    def __init__(self, path: Any, kind: str = "query", catalog: Any = None) -> None:
        self.path, self.kind, self.catalog = path, kind, catalog
        self.held: list[Row] = []
        (path / "in").mkdir()

    def add(self, *rows: Row) -> None:
        self.held += rows
        pq.write_table(self.table(list(rows)), self.path / "in" / f"{rows[0][0]}.parquet")

    def forget(self, n: int) -> None:
        self.held = [r for r in self.held if r[0] != n]
        (self.path / "in" / f"{n}.parquet").unlink()

    @staticmethod
    def table(rows: Sequence[Row]) -> pa.Table:
        names = SCHEMA.names
        return pa.Table.from_pylist([dict(zip(names, r, strict=True)) for r in rows], SCHEMA)

    def source(self) -> Any:
        if self.kind == "files":
            return from_files(str(self.path / "in"), name="t")

        def query(since: Any) -> pa.Table:
            return self.table([r for r in self.held if since is None or r[0] > since])

        return from_query(query, cursor_on="n", name="t", schema=SCHEMA)

    def job(self, *requires: Any) -> Any:
        """The node, as a process that starts makes it."""

        @sv.transform(
            requires={"t": list(requires) or [_.v > 0, sv.unique("id")]}, on_violation="quarantine"
        )
        def good(t: Any) -> Any:
            return t

        sink = (
            DeltaSink(str(self.path / "out"))
            if self.catalog is None
            else IcebergSink(self.catalog, "db.out")
        )
        return good(self.source()).write(sink)

    def _stored(self, name: str) -> pa.Table:
        if self.catalog is None:
            return DeltaSource(str(self.path / name)).snapshot().table
        return self.catalog.load_table(f"db.{name}").scan().to_arrow()

    def out(self) -> list[int]:
        return sorted(self._stored("out")["n"].to_pylist())

    def entries(self) -> list[dict[str, Any]]:
        """The rows of the quarantine table, with the row set aside read."""
        rows = self._stored("out_quarantine").to_pylist()
        return [{**r, "row": tuple(_quarantine.decode_row(r["row"]).values())} for r in rows]

    def aside_rows(self) -> dict[Row, int]:
        """The copies set aside of each row."""
        out: Counter[Row] = Counter()  # copies that are let go are a row of their own
        for r in self.entries():
            out[r["row"]] += r["copies"]
        return dict(out)

    def aside(self) -> dict[int, int]:
        """The copies set aside of each row, by its `n`."""
        out: Counter[int] = Counter()
        for (n, _id, _v), copies in self.aside_rows().items():
            out[n] += copies
        return dict(out)


@pytest.fixture(params=["delta", "iceberg"])
def catalog(tmp_path, request) -> Any:
    if request.param == "delta":
        return None
    sql = pytest.importorskip("pyiceberg.catalog.sql")
    place = {"uri": f"sqlite:///{tmp_path}/c.db", "warehouse": f"file://{tmp_path}/warehouse"}
    (tmp_path / "warehouse").mkdir()
    out = sql.SqlCatalog("c", **place)
    out.create_namespace("db")
    return out


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("kind", ["query", "files"])
def test_rows_that_the_source_forgot_stay_in_quarantine(tmp_path, catalog, kind, engine) -> None:
    lake = Lake(tmp_path, kind, catalog)
    lake.add((1, 1, 1))
    lake.add((2, 2, -1))
    lake.add((3, 3, None))
    lake.job().refresh(engine=engine)
    before = lake._stored("out_quarantine").to_pylist()
    lake.forget(2)
    lake.forget(3)
    for _again in range(2):
        job = lake.job()
        done = job.refresh(engine=engine)
        assert done.nodes[0].started.startswith("resumed from")
        assert lake.aside() == {2: 1, 3: 1}
    # With the time and the version at which they were set aside.
    assert sorted(map(str, lake._stored("out_quarantine").to_pylist())) == sorted(map(str, before))
    lake.add((4, 4, -4))
    job.refresh(engine=engine)
    assert (lake.out(), lake.aside()) == ([1], {2: 1, 3: 1, 4: 1})


@pytest.mark.parametrize("engine", PROFILED)
def test_a_row_stays_aside_whose_partner_the_source_forgot(tmp_path, engine) -> None:
    """Alone, its key is on one row, and it went to the base table but not to the sink."""
    lake = Lake(tmp_path)
    lake.add((1, 7, 1), (2, 8, 1))
    lake.add((3, 7, 2))
    lake.job().refresh(engine=engine)
    assert (lake.out(), lake.aside()) == ([2], {1: 1, 3: 1})
    lake.held = lake.held[1:]
    job = lake.job()
    job.refresh(engine=engine)
    assert (lake.out(), lake.aside()) == ([2], {1: 1, 3: 1})
    lake.add((4, 9, 1))
    job.refresh(engine=engine, audit=True)
    lake.add((5, 7, 3))
    job.refresh(engine=engine, audit=True)
    assert (lake.out(), lake.aside()) == ([2, 4], {1: 1, 3: 1, 5: 1})


def test_a_repeated_copy_stays_aside_whose_kept_row_the_source_forgot(tmp_path) -> None:
    lake = Lake(tmp_path)
    lake.add((1, 7, 1), (1, 7, 1), (1, 7, 1), (2, 8, 1))
    lake.job().refresh()
    assert (lake.out(), lake.aside()) == ([1, 2], {1: 2})
    for left in (lake.held[2:], lake.held[3:]):  # one copy, then none
        lake.held = left
        lake.job().refresh()
        assert (lake.out(), lake.aside()) == ([1, 2], {1: 2})
    job = lake.job()
    job.refresh()
    lake.add((3, 7, 5))  # the kept copy is in the sink alone, so it stays (ruling 627)
    job.refresh()
    assert (lake.out(), lake.aside()) == ([1, 2], {1: 2, 3: 1})


def test_a_row_that_the_source_returns_again_counts_once(tmp_path) -> None:
    lake = Lake(tmp_path)
    lake.add((1, 1, 1), (2, 2, -1))
    lake.job().refresh()
    lake.held = lake.held[:1]
    lake.job().refresh()
    lake.held = [(1, 1, 1), (2, 2, -1)]
    lake.job().refresh()
    assert (lake.out(), lake.aside()) == ([1], {2: 1})


def test_a_source_that_keeps_its_rows_decides_alone(tmp_path) -> None:
    """A row deleted from a Delta table while the job was down is deleted."""
    from deltalake import DeltaTable, write_deltalake

    uri = str(tmp_path / "t")
    feed = {"delta.enableChangeDataFeed": "true"}
    write_deltalake(uri, Lake.table([(1, 1, 1), (2, 2, -1), (3, 3, -3)]), configuration=feed)
    lake = Lake(tmp_path)
    lake.source = lambda: DeltaSource(uri, name="t")  # type: ignore[method-assign]
    lake.job().refresh()
    DeltaTable(uri).delete("n = 2")
    lake.job().refresh()
    assert lake.aside() == {3: 1}


def test_a_row_deleted_from_the_quarantine_table_stays_deleted(tmp_path) -> None:
    from deltalake import DeltaTable

    lake = Lake(tmp_path)
    lake.add((1, 1, 1), (2, 2, -1), (3, 3, -1))
    lake.job().refresh()
    lake.held = lake.held[:1]
    DeltaTable(str(tmp_path / "out_quarantine")).delete("row like '%\"n\": 2,%'")
    assert lake.aside() == {3: 1}
    lake.job().refresh()
    assert lake.aside() == {3: 1}


def aside_then_forgotten(tmp_path: Any, *rows: Row) -> Lake:
    """A lake whose node set the rows with a `v` below 1 aside, which are gone since."""
    lake = Lake(tmp_path)
    lake.add((1, 1, 1), *rows)
    lake.job().refresh()
    lake.held = lake.held[:1]
    return lake


@pytest.mark.parametrize("forgotten", [True, False])
def test_the_new_rules_judge_a_forgotten_row_like_any_other(tmp_path, forgotten) -> None:
    lake = aside_then_forgotten(tmp_path, (2, 2, -1), (3, 3, -9))
    if not forgotten:
        lake.held += [(2, 2, -1), (3, 3, -9)]
    for _again in range(2):
        lake.job(_.v > -5, sv.unique("id")).refresh()
        assert (lake.out(), lake.aside()) == ([1, 2], {3: 1})


@pytest.mark.parametrize("forgotten", [True, False])
def test_without_a_rule_every_row_goes_to_the_node(tmp_path, forgotten) -> None:
    """#5940: the table kept the rows, and the sink had them too."""

    @sv.transform()
    def every(t: Any) -> Any:
        return t

    lake = aside_then_forgotten(tmp_path, (2, 2, -1))
    if not forgotten:
        lake.held.append((2, 2, -1))
    node = every(lake.source()).write(DeltaSink(str(tmp_path / "out")))
    node.refresh()
    assert (lake.out(), lake.aside()) == ([1, 2], {})
    written = DeltaSource(str(tmp_path / "out_quarantine")).latest()
    lake.add((4, 4, -4))
    node.refresh()
    node = every(lake.source()).write(DeltaSink(str(tmp_path / "out")))
    node.refresh()
    assert (lake.out(), lake.aside()) == ([1, 2, 4], {})
    assert DeltaSource(str(tmp_path / "out_quarantine")).latest() == written


@pytest.mark.parametrize("policy", ["error", "hold"])
def test_a_forgotten_row_breaks_a_rule_that_no_longer_sets_aside(tmp_path, policy) -> None:
    lake = aside_then_forgotten(tmp_path, (2, 2, -1))

    @sv.transform(requires={"t": [_.v > 0, sv.unique("id")]}, on_violation=policy)
    def good(t: Any) -> Any:
        return t

    node = good(lake.source()).write(DeltaSink(str(tmp_path / "out")))
    if policy == "hold":
        assert node.refresh().nodes[0].held
    else:
        with pytest.raises(PreconditionError, match=r"1 row\(s\) of t violate"):
            node.refresh()
    assert (lake.out(), lake.aside()) == ([1], {2: 1})


STEP = st.tuples(
    st.lists(st.tuples(st.integers(1, 4), st.sampled_from([1, 2, -1, None])), max_size=3),
    st.booleans(),
    st.integers(0, 2),
    st.booleans(),
)


def stop_between(monkeypatch: pytest.MonkeyPatch, job: Any) -> None:
    """Refresh `job`, which stops after the quarantine's write and before the sink's."""

    def stop(*_args: Any, **_kw: Any) -> None:
        raise OSError("stopped")

    with monkeypatch.context() as m:
        m.setattr(DeltaSink, "_write", stop)
        with pytest.raises(OSError, match="stopped"):
            job.refresh()


@settings(
    max_examples=15, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(steps=st.lists(STEP, min_size=2, max_size=5))
def test_a_job_that_restarts_ends_like_one_that_runs_on(tmp_path_factory, steps) -> None:
    """Each step adds rows, some of them twice: those of id 3 share their key with later
    ones, those of id 4 don't. The source may forget what was set aside before, with the
    kept copy of a row unless it has id 3. One of the two jobs may stop between its two
    writes, again and again, or restart."""
    root = tmp_path_factory.mktemp("lakes")
    lakes = []
    for name in ("runs", "restarts"):
        (root / name).mkdir()
        lakes.append(Lake(root / name))
    runs, restarts = lakes
    running, job = runs.job(), restarts.job()

    def stop(*_args: Any, **_kw: Any) -> None:
        raise OSError("stopped")

    old: set[Row] = set()
    for i, (rows, forget, stops, restart) in enumerate(steps, 1):
        for lake in lakes:
            for m, (id_, v) in enumerate(rows):
                n = 10 * i + m
                lake.held += [(n, n if id_ == 4 else id_, v)] * (1 + (id_ > 2))
        running.refresh()
        for _stop in range(stops):
            with pytest.MonkeyPatch.context() as m, contextlib.suppress(OSError):
                m.setattr(DeltaSink, "_write", stop)
                job.refresh()
            job = restarts.job()
        if forget:
            for lake in lakes:
                lake.held = [r for r in lake.held if r not in old]
        if restart:
            job = restarts.job()
        for _again in range(1 + restart):
            job.refresh()
        assert (restarts.out(), restarts.aside_rows()) == (runs.out(), runs.aside_rows())
        kept = runs.out()
        old = {r for r in runs.aside_rows() if r[1] != 3 or r[0] not in kept}


def test_a_stop_counts_a_repeated_copy_once(stopped) -> None:
    """One copy is in the sink and one is set aside. The source forgets both, and
    the job stops on a batch that has nothing to do with them."""
    lake = stopped([(1, 1, 1), (1, 1, 1)], [(2, 2, 2)])
    lake.held = lake.held[2:]
    for _again in range(2):
        lake.job().refresh()
        assert (lake.out(), lake.aside()) == ([1, 2], {1: 1})


@pytest.mark.parametrize("clash", [(6, 1, 9), (6, 9, 1), (6, None, 1)])
def test_a_stop_counts_a_repeated_row_with_a_clash_once(tmp_path, monkeypatch, clash) -> None:
    """The batch set aside the copy that the sink has, beside the one set aside before,
    for either of two keys."""
    rules = sv.unique("id"), sv.unique("v")
    lake = Lake(tmp_path)
    lake.add((3, 1, 1), (3, 1, 1))
    lake.job(*rules).refresh()
    lake.add(clash)
    stop_between(monkeypatch, lake.job(*rules))
    for _again in range(2):
        lake.job(*rules).refresh()
        assert (lake.out(), lake.aside()) == ([], {3: 2, 6: 1})


@pytest.mark.parametrize(
    ("first", "out", "aside"),
    [
        ([(1, 1, 7), (2, 2, 7)], [1], {2: 1, 3: 1}),
        ([(1, 1, 7), (1, 1, 7), (2, 2, 7)], [1], {1: 1, 2: 1, 3: 1}),
    ],
)
def test_a_row_that_a_batch_lets_go_stays_until_the_sink_has_it(
    tmp_path, monkeypatch, first, out, aside
) -> None:
    """Row 3 has the first key of row 2, so row 1 is alone with the second key. The job
    stops before the sink has row 1, and the source forgets both."""
    lake, rules = Lake(tmp_path), (sv.unique("id"), sv.unique("v"))
    lake.held = list(first)
    lake.job(*rules).refresh()
    before = lake.aside()
    lake.held.append((3, 2, 8))
    stop_between(monkeypatch, lake.job(*rules))
    assert lake.aside() == {**before, 3: 1}
    lake.held = lake.held[-1:]
    for _again in range(2):
        job = lake.job(*rules)
        job.refresh()
        job.refresh()
        assert (lake.out(), lake.aside()) == (out, aside)


AGAIN = [[2], [2, 2], [2, 3], [3], [3, 3]]
"""The lost batch, by the value of each row of id 1. Row 1 of the source has value 2."""


@pytest.mark.parametrize("audit", [False, True])
@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("lost", AGAIN)
@pytest.mark.parametrize("copies", [1, 2])
def test_a_row_sent_again_in_a_lost_batch_counts_once(
    tmp_path, monkeypatch, copies, lost, engine, audit
) -> None:
    """The source forgot nothing: after the restart it sends the lost batch again, with
    another row or not. The job ends as the source's rows say (#6671)."""
    for at, later in enumerate([(9, 9), (1, 2), (1, 3)]):
        (tmp_path / f"{at}").mkdir()
        lake, log = Lake(tmp_path / f"{at}"), [(True, (1, 1, 2))] * copies
        lake.source = lambda log=log: Log(log, set())  # type: ignore[misc]
        lake.job().refresh(engine=engine)
        log += [(True, (1, 1, v)) for v in lost]
        stop_between(monkeypatch, lake.job())
        log.append((True, (1, *later)))
        have = Counter(r for _up, r in log)
        clash = len({v for _n, id_, v in have if id_ == 1}) > 1
        aside = {r: c - (0 if clash and r[1] == 1 else 1) for r, c in have.items()}
        for _again in range(2):
            lake.job().refresh(engine=engine, audit=audit)
            assert lake.out() == [1] * ((not clash) + (later == (9, 9)))
            assert lake.aside_rows() == {r: c for r, c in aside.items() if c}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("other", [False, True])
@pytest.mark.parametrize("lost", [1, 2])
@pytest.mark.parametrize(("copies", "gone"), [(1, 1), (2, 1), (2, 2), (3, 1), (3, 2), (3, 3)])
def test_a_copy_of_a_lost_batch_that_is_deleted_counts_once(
    tmp_path, monkeypatch, copies, lost, gone, other, engine
) -> None:
    """The source adds copies of a row in the lost batch, and deletes some before the
    restart, or adds another row of its key too (#6681)."""
    row, new = (1, 1, 2), (1, 1, 3)
    lake, log = Lake(tmp_path), [(True, row)] * copies
    lake.source = lambda: Log(log, set())  # type: ignore[method-assign]
    lake.job().refresh(engine=engine)
    log += [(True, row)] * lost
    stop_between(monkeypatch, lake.job())
    log += [(False, row)] * gone + [(True, new)] * other
    left = copies + lost - gone  # a row at least: a batch deletes what the last one left
    for _again in range(2):
        lake.job().refresh(engine=engine)
        aside = {row: left, new: 1} if other else {row: left - 1}
        assert lake.aside_rows() == {r: c for r, c in aside.items() if c}
        assert lake.out() == [1] * (not other)
    log += [(False, row)] * left
    lake.job().refresh(engine=engine)
    assert (lake.out(), lake.aside_rows()) == ([1] * other, {})


@pytest.mark.parametrize("key", [2, None])
def test_a_row_that_new_rules_let_pass_is_not_called_deleted(tmp_path, monkeypatch, key) -> None:
    """Between the two writes, the table gives the row as one that passes now."""
    lake, log = Lake(tmp_path), [(True, (1, 1, 1)), (True, (2, key, -1))]
    lake.source = lambda: Log(log, set())  # type: ignore[method-assign, arg-type]
    lake.job(_.v > 0, sv.unique("id")).refresh()
    for rules in ([_.v > -9], [_.v > -9, sv.unique("id")]):
        stop_between(monkeypatch, lake.job(*rules))
        assert [r["reason"] for r in lake.entries()] == [_quarantine.LET_GO]
    lake.job(_.v > -9).refresh()
    assert (lake.out(), lake.aside()) == ([1, 2], {})


@pytest.mark.parametrize("forgets", [False, True])
def test_the_table_between_the_two_writes(tmp_path, monkeypatch, forgets) -> None:
    """Of a source that forgets rows, it tells what the refresh changed since the sink's
    state. The reasons are stored format: a job that restarts reads the last one (#6688)."""
    row, passes, gone = (1, 1, -1), (2, 2, 2), (3, 3, -3)
    lake, given = Lake(tmp_path), (row, passes, (4, 2, 4), gone)
    log: list[tuple[bool, Row]] = [(True, r) for r in given]
    if forgets:
        lake.source = lambda: Log(log, set())  # type: ignore[method-assign]
    else:
        lake.source = lambda: from_frame(  # type: ignore[method-assign]
            lambda: Log(log, set()).restore(len(log)), name="t", schema=SCHEMA
        )
    lake.job().refresh()
    log += [(True, row), (False, (4, 2, 4)), (False, gone)]
    stop_between(monkeypatch, lake.job())
    first = min(r["source_version"] for r in lake.entries())
    got = [
        (r["row"][0], r["copies"], bool(r["conditions"]), r["source_version"] > first, r["reason"])
        for r in lake.entries()
    ]
    if not forgets:
        assert [r[:4] for r in got] == [(1, 2, True, False)]
        return
    assert sorted((n, copies, aside, later) for n, copies, aside, later, _reason in got) == [
        (1, 1, True, False),
        (1, 1, True, True),
        (2, 1, False, False),
        (3, 1, False, False),
        (4, 1, False, False),
    ]
    reasons = {n: reason for n, _copies, aside, _later, reason in got if not aside}
    assert reasons == {
        2: "passes now, and leaves this table once the node has it",
        3: "deleted by the source, and leaves this table once the node has that",
        4: "deleted by the source, and leaves this table once the node has that",
    }


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_row_deleted_in_the_gap_leaves_by_hand(tmp_path, monkeypatch, engine) -> None:
    """The limit in how-to-quarantine.md: the lost batch had row 3, and the source's next one
    names neither it nor its delete. Its entry is deleted by hand, and the row that clashed
    with it goes to the node once the source has deleted it and added it again (ruling 672)."""
    from deltalake import DeltaTable

    monkeypatch.setenv("SVERIFY_ENGINE", engine)
    lake = Lake(tmp_path)
    log: list[tuple[bool, Row]] = [(True, (1, 1, 1))]
    lake.source = lambda: Log(log, set())  # type: ignore[method-assign]
    lake.job().refresh()
    log += [(True, (2, 2, 2)), (True, (3, 2, 3))]
    stop_between(monkeypatch, lake.job())
    log.remove((True, (3, 2, 3)))
    for again in range(2):
        said = str(lake.job().refresh())
        assert ("kept 1 row(s) that a refresh which stopped" in said) == (not again)
        assert (lake.out(), lake.aside()) == ([1], {2: 1, 3: 1})
    DeltaTable(str(tmp_path / "out_quarantine")).delete("row like '%\"n\": 3,%'")
    lake.job().refresh()
    assert (lake.out(), lake.aside()) == ([1], {2: 1})
    log.append((False, (2, 2, 2)))
    lake.job().refresh()
    assert (lake.out(), lake.aside()) == ([1], {})
    log.append((True, (2, 2, 2)))
    for _again in range(2):
        lake.job().refresh()
        assert (lake.out(), lake.aside()) == ([1, 2], {})


def test_a_stop_may_change_why_a_row_is_set_aside(tmp_path, monkeypatch) -> None:
    """Row 2 has the second key of row 1, which is stored and forgotten. The lost batch
    set it aside for its first key, with row 3."""
    lake, rules = Lake(tmp_path), (sv.unique("id"), sv.unique("v"))
    lake.held = [(1, 1, 7)]
    lake.job(*rules).refresh()
    lake.held = [(2, 2, 7)]
    lake.job(*rules).refresh()
    assert (lake.out(), lake.aside()) == ([1], {2: 1})
    lake.held.append((3, 2, 7))
    stop_between(monkeypatch, lake.job(*rules))
    for _again in range(2):
        lake.job(*rules).refresh()
        assert (lake.out(), lake.aside()) == ([1], {2: 1, 3: 1})


@pytest.mark.parametrize("forgets", [False, True])
@pytest.mark.parametrize("restarts", [False, True])
@pytest.mark.parametrize(("copies", "aside"), [(1, {2: 1, 3: 1}), (2, {1: 1, 2: 1, 3: 1})])
def test_a_failed_second_write_is_made_up_for(
    tmp_path, monkeypatch, copies, aside, restarts, forgets
) -> None:
    """The sink has row 1, and the write that takes it out of the quarantine table fails."""
    lake, rules = Lake(tmp_path), (sv.unique("id"), sv.unique("v"))
    lake.held = [(1, 1, 7)] * copies + [(2, 2, 7)]
    job = lake.job(*rules)
    job.refresh()
    lake.held.append((3, 2, 8))
    write, calls = DeltaSink._write_quarantine, []

    def second(self: DeltaSink, *args: Any) -> None:
        calls.append(args)
        if len(calls) == 2:
            raise OSError("stopped")
        write(self, *args)

    with monkeypatch.context() as m:
        m.setattr(DeltaSink, "_write_quarantine", second)
        with pytest.raises(OSError, match="stopped"):
            job.refresh()
    assert (lake.out(), lake.aside()) == ([1], {1: copies, 2: 1, 3: 1})
    if forgets:
        lake.held = lake.held[-1:]
    for _again in range(3):
        if restarts:
            job = lake.job(*rules)
        job.refresh()
        assert (lake.out(), lake.aside()) == ([1], aside)


def test_an_older_table_may_name_a_version_beyond_its_record(tmp_path) -> None:
    """A release up to 0.12.1 kept the version of a job that stopped, which had counted
    further than the one that wrote the table and the sink."""
    lake = Lake(tmp_path, "files")
    lake.add((1, 1, 1))
    lake.add((10, 10, 1), (10, 10, 1))
    lake.job().refresh()
    table = DeltaSink(str(tmp_path / "out_quarantine"))
    rows, record = table._read_quarantine() or pytest.fail("no table")
    later = pa.array([v + 1 for v in rows["source_version"].to_pylist()], pa.int64())
    at = rows.schema.get_field_index("source_version")
    table._write_quarantine(rows.set_column(at, rows.schema.field(at), later), record)
    lake.forget(10)
    job = lake.job()
    job.refresh()
    lake.add((20, 20, 1))
    job.refresh()
    assert (lake.out(), lake.aside()) == ([1, 10, 20], {10: 1})


@pytest.mark.parametrize("again", [False, True])
def test_a_job_that_stopped_may_have_counted_further(tmp_path, monkeypatch, again) -> None:
    """It read two files one by one, and the next job reads them at once: the row set
    aside is of the state that the sink has, also for a job that stops `again`."""
    lake = Lake(tmp_path, "files")
    lake.add((1, 1, 1))
    job = lake.job()
    lake.add((10, 10, 1), (10, 10, 1))
    stop_between(monkeypatch, job)
    job = lake.job()
    job.refresh()
    if again:
        lake.add((20, 20, 1))
        stop_between(monkeypatch, job)
    lake.forget(10)
    job = lake.job()
    job.refresh()
    if not again:
        lake.add((20, 20, 1))
    job.refresh()
    assert (lake.out(), lake.aside()) == ([1, 10, 20], {10: 1})


@pytest.fixture
def stopped(tmp_path, monkeypatch) -> Callable[..., Lake]:
    """A lake whose job stopped after it wrote the quarantine for `more`, and before
    the sink."""

    def run(first: list[Row], more: list[Row]) -> Lake:
        lake = Lake(tmp_path)
        lake.add(*first)
        job = lake.job()
        job.refresh()
        lake.add(*more)
        stop_between(monkeypatch, job)
        return lake

    return run


def test_a_failed_write_loses_no_row_that_the_new_rules_let_pass(tmp_path, monkeypatch) -> None:
    """The quarantine table lets the only copy go once the sink has it."""
    lake = aside_then_forgotten(tmp_path, (2, 2, -1), (3, 3, -9))
    rules = _.v > -5, sv.unique("id")
    with monkeypatch.context() as m:

        def stop(*_args: Any, **_kw: Any) -> None:
            raise OSError("stopped")

        m.setattr(DeltaSink, "_write", stop)
        with pytest.raises(OSError, match="stopped"):
            lake.job(*rules).refresh()
    assert (lake.out(), lake.aside()) == ([1], {2: 1, 3: 1})
    with monkeypatch.context() as m:
        m.setattr(DeltaSink, "_write_quarantine", stop)
        with pytest.raises(OSError, match="stopped"):
            lake.job(*rules).refresh()
    assert (lake.out(), lake.aside()) == ([1, 2], {2: 1, 3: 1})
    for _again in range(2):
        lake.job(*rules).refresh()
        assert (lake.out(), lake.aside()) == ([1, 2], {3: 1})


BATCHES = {
    "a bad row": [(2, 2, -1)],
    "a second row of a key": [(2, 1, 5)],
    "both, and a good row": [(2, 1, 5), (3, 3, -3), (4, 4, 4)],
    "more copies of a row set aside": [(2, 9, -9), (2, 9, -9)],
}


@pytest.mark.parametrize("forgets", ["all", "none", "only the first"])
@pytest.mark.parametrize("batch", BATCHES)
def test_a_stop_between_the_two_writes(tmp_path, stopped, batch, forgets) -> None:
    """The table is ahead of the sink. The batch comes again, or part of it, and the
    restarted job ends where a job without the stop does; a row that the source has
    forgotten since stays in the table."""
    more = BATCHES[batch]
    lake = stopped([(0, 8, -8), (1, 1, 1)], more)
    ahead = lake.aside()
    left = {"all": [], "none": more, "only the first": more[1:]}[forgets]
    lake.held = lake.held[:2] + left
    for _again in range(2):
        job = lake.job()
        job.refresh()
        # A row of the sink waits there for the batch that takes it out.
        assert lake.aside() | dict.fromkeys(set(lake.out()) & set(ahead), 1) == ahead
    lake.add((7, 7, 7))
    job.refresh()
    lake.job().refresh()
    assert lake.aside() == ahead
    want = {1, 7} | ({4} if (4, 4, 4) in left else set())
    assert lake.out() == sorted(want - set(ahead))


class Log(Source):
    """`t` from a log of rows added and deleted, whose old rows may be purged."""

    def __init__(self, log: list[tuple[bool, Row]], purged: set[Row]) -> None:
        super().__init__("t", schema=SCHEMA, assumes="the log keeps its deletes")
        self.log, self.purged = log, purged

    def read(self, since: Any) -> Batch | None:
        new = self.log[since or 0 :]
        if not new:
            return None
        added, deleted = ([r for up, r in new if up is add] for add in (True, False))
        table, deletes = Lake.table(added), Lake.table(deleted)
        return Batch(kind="changes", table=table, deletes=deletes, cursor=len(self.log))

    def restore(self, cursor: Any) -> pa.Table:
        rows = Counter(r for up, r in self.log[:cursor] if up and r not in self.purged)
        rows.subtract(r for up, r in self.log[:cursor] if not up and r not in self.purged)
        return Lake.table(list(rows.elements()))


@pytest.mark.parametrize("down", [False, True])
def test_a_deleted_row_is_not_taken_for_a_forgotten_one(tmp_path, down) -> None:
    """Rows 2 and 3 are set aside. The source deletes 2, while the job is `down` or
    before it stops, and purges 3."""
    lake, purged = Lake(tmp_path), set[Row]()
    log: list[tuple[bool, Row]] = [(True, r) for r in [(1, 1, 1), (2, 2, -1), (3, 3, -1)]]
    lake.source = lambda: Log(log, purged)  # type: ignore[method-assign]
    job = lake.job()
    job.refresh()
    assert lake.aside() == {2: 1, 3: 1}
    log.append((False, (2, 2, -1)))
    if not down:
        job.refresh()
    purged.add((3, 3, -1))
    for _again in range(2):
        assert lake.job().refresh().nodes[0].started.startswith("resumed from")
        assert (lake.out(), lake.aside()) == ([1], {3: 1})


LOST = {
    # What the source has, the batch that is lost with its deletes, and the end.
    "a copy deleted": ([(1, 9, -9)] * 3, [], [(1, 9, -9)], [], {1: 2}),
    "a row released": ([(1, 1, 5), (2, 1, 6)], [], [(1, 1, 5)], [2], {}),
    "a row released, and one set aside": (
        [(1, 1, 5), (2, 1, 6)],
        [(3, 3, -3)],
        [(1, 1, 5)],
        [2],
        {3: 1},
    ),
}


@pytest.mark.parametrize("forgets", [False, True])
@pytest.mark.parametrize("case", LOST)
def test_a_lost_batch_that_deletes_counts_once(tmp_path, monkeypatch, case, forgets) -> None:
    """The quarantine table had the batch already, and the next job reads it again (#6265)."""
    first, new, deleted, out, aside = LOST[case]
    lake, log, purged = Lake(tmp_path), [(True, r) for r in first], set[Row]()
    lake.source = lambda: Log(log, purged)  # type: ignore[method-assign]
    lake.job().refresh()
    log += [*((True, r) for r in new), *((False, r) for r in deleted)]
    stop_between(monkeypatch, lake.job())
    if forgets:
        purged |= {*first, *new} - {*deleted}  # a source can't delete a row it forgot
    for _again in range(2):
        assert "which stopped" not in str(lake.job().refresh())  # the batch brought every copy
        assert (lake.out(), lake.aside()) == (out, aside)


@pytest.mark.parametrize("restarts", [False, True])
def test_a_stop_may_list_a_row_that_the_sink_has(tmp_path, monkeypatch, restarts) -> None:
    """Ruling 625, amendment A: the job knew row 1, which the source had purged, and set
    it aside with row 2 for their key. It stopped before the sink's write, so the sink
    keeps row 1. Row 1 is never stored a second time, also once row 2 is deleted."""
    lake, purged = Lake(tmp_path), set[Row]()
    log: list[tuple[bool, Row]] = [(True, (1, 1, 5))]
    lake.source = lambda: Log(log, purged)  # type: ignore[method-assign]
    job = lake.job()
    job.refresh()
    purged.add((1, 1, 5))
    log.append((True, (2, 1, 6)))
    stop_between(monkeypatch, job)
    job = lake.job()
    for _again in range(2):
        job.refresh()
        assert (lake.out(), lake.aside()) == ([1], {1: 1, 2: 1})
    log.append((False, (2, 1, 6)))
    for _again in range(3):
        if restarts:
            job = lake.job()
        job.refresh()
        assert lake.out() == [1]
        assert 2 not in lake.aside()


@pytest.mark.parametrize("version", ["0.8.0", "0.11.0", "0.12.0"])
def test_the_table_of_an_older_release_is_read_as_it_is(tmp_path, version) -> None:
    """The rows it has stay, also if this job's source never returned them."""
    formats = pytest.importorskip("sverify_dev.formats")
    stored = Path(__file__).parent / "formats" / version / "quarantine" / "doubled_quarantine"
    shutil.copytree(stored, tmp_path / "doubled_quarantine")
    table = DeltaSource(str(tmp_path / "doubled_quarantine"))
    before = sorted(map(str, table.snapshot().table.to_pylist()))
    assert before

    def query(since: Any) -> pa.Table:
        return formats.ORDERS.slice(0, 0 if since is not None else None)

    source = from_query(query, cursor_on="id", name="orders")
    source.on_violation = "quarantine"
    node = formats.doubled(source).write(DeltaSink(str(tmp_path / "doubled")))
    node.refresh()
    assert sorted(map(str, table.snapshot().table.to_pylist())) == before


# A required key and a stored row that the source forgot (#6266, ruling 627)

SHAPES: dict[str, Callable[[Any], Any]] = {
    "whole row": lambda t: t,
    "renamed": lambda t: t.select("n", key=t.id),
    "one of each": lambda t: t.group_by("id").agg(n=_.n.max()),
    "joined to itself": lambda t: t.join(t.view(), "n").select("n", "id"),
    "in SQL": lambda t: sv.sql("SELECT n, id AS k FROM t WHERE n > 0", tables={"t": t}),
    # The stored rows can't answer (how-to-custom-io.md, "Sources whose old rows are purged").
    "key dropped": lambda t: t.select("n", "v"),
    "a count": lambda t: t.group_by("v").agg(n=_.n.max()),
}
SILENT = {"key dropped", "a count"}


def unique_job(lake: Lake, policy: Any, shape: str = "whole row") -> Any:
    @sv.transform(requires={"t": [sv.unique("id")]}, on_violation=policy)
    def good(t: Any) -> Any:
        return SHAPES[shape](t)

    path = str(lake.path / "out")
    return good(lake.source()).write(
        DeltaSink(path) if lake.catalog is None else IcebergSink(lake.catalog, "db.out")
    )


def forgotten_key(lake: Lake, policy: Any, shape: str = "whole row", engine: Any = None) -> Any:
    """The job after a restart: the sink has row 1 with id 7, and the source doesn't."""
    lake.add((1, 7, 1))
    lake.add((2, 8, 2))
    unique_job(lake, policy, shape).refresh(engine=engine)
    lake.forget(1)
    return unique_job(lake, policy, shape)


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("policy", ["error", "hold", "quarantine"])
@pytest.mark.parametrize("while_down", [True, False])
def test_a_new_row_with_the_key_of_a_stored_one(tmp_path, shape, policy, while_down) -> None:
    lake = Lake(tmp_path)
    job = forgotten_key(lake, policy, shape)
    if not while_down:
        job.refresh()
    lake.add((3, 7, 5))
    if shape in SILENT:
        done = job.refresh().nodes[0]
        assert lake.out() == [1, 2, 3]
        assert "among the rows that the source still returns" in str(done.report)
        return
    if policy == "error":
        with pytest.raises(PreconditionError, match="already stored, and the source no longer"):
            job.refresh()
    else:
        done = job.refresh()
        assert done.outcome == {"hold": "held", "quarantine": "quarantined"}[policy]
        assert "still returns" not in str(done)
    assert lake.out() == [1, 2]
    if policy != "error":
        assert lake.aside() == ({3: 1} if policy == "quarantine" else {})


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("kind", ["query", "files"])
def test_a_stored_key_keeps_a_row_aside(tmp_path, catalog, kind, engine) -> None:
    """At each later restart and batch, though the source returns the row alone."""
    lake = Lake(tmp_path, kind, catalog)
    job = forgotten_key(lake, "quarantine", engine=engine)
    lake.add((3, 7, 5))
    job.refresh(engine=engine)
    (row,) = lake._stored("out_quarantine").to_pylist()
    assert row["reason"] == "id = 7 is already stored, and the source no longer returns that row"
    for n in (4, 5):
        job = unique_job(lake, "quarantine")
        job.refresh(engine=engine, audit=False)
        assert (lake.out()[:2], lake.aside()) == ([1, 2], {3: 1})
        lake.add((n, 10 + n, 1))
        job.refresh(engine=engine)
        assert (lake.out()[:2], lake.aside()) == ([1, 2], {3: 1})
    lake.forget(3)
    job = unique_job(lake, "quarantine")
    lake.add((6, 7, 6))
    job.refresh(engine=engine)
    assert (lake.out(), lake.aside()) == ([1, 2, 4, 5], {3: 1, 6: 1})


JOINS: dict[str, Callable[[Any, Any], Any]] = {
    "the key is in no column": lambda s, t: s.join(t, s.id2 == t.id).select("k", "v"),
    "the join's other column": lambda s, t: s.join(t, s.id2 == t.id).select("k", "id2", "v"),
    "a left join": lambda s, t: s.left_join(t, s.id2 == t.id).select("k", "v"),
}


@pytest.mark.parametrize("policy", ["error", "quarantine"])
@pytest.mark.parametrize("join", JOINS)
def test_a_guarantee_that_rests_on_a_forgotten_key(tmp_path, join, policy) -> None:
    """`unique("k")` is proved from the key of `t`. A batch that would break it
    raises, whatever `on_violation` says (ruling 627, amendment A)."""
    lake = Lake(tmp_path)
    pairs = pa.table({"k": [100, 200], "id2": [7, 8]})

    def job() -> Any:
        @sv.transform(
            requires={"t": [sv.unique("id")], "s": [sv.unique("k")]},
            ensures=[sv.unique("k"), "k > 0 OR k <= 0 OR k IS NULL"],
            on_violation=policy,
        )
        def paired(s: Any, t: Any) -> Any:
            return JOINS[join](s, t)

        left = StaticSource(pairs, version=1, name="s")
        return paired(left, lake.source()).write(DeltaSink(str(tmp_path / "out")))

    def stored() -> list[tuple[Any, ...]]:
        rows = lake._stored("out").select(["k", "v"]).to_pylist()
        return sorted(tuple(r.values()) for r in rows)

    lake.add((1, 7, 1))
    lake.add((2, 8, 2))
    first = job()
    assert "ensures out" not in str(first.refresh())
    assert first._stage.view.resting == []
    lake.forget(1)
    lake.add((3, 9, 3))  # in no pair
    again = job()
    if join != "a left join":  # it stops at any purge
        again.refresh()
        # Proved again without the key: only what needed it falls.
        assert again._stage.view.resting == [sv.unique("k")]
    lake.add((4, 7, 5))
    with pytest.raises((PostconditionError, SinkKept)) as e:
        again.refresh()
    if join == "the key is in no column":
        assert "violate unique(k), such as {'k': 100}" in str(e.value)
        assert "It was proved from unique(id) on t, which can't be checked" in str(e.value)
    assert stored() == [(100, 1), (200, 2)]


def test_a_null_of_an_outer_join_is_no_key(tmp_path) -> None:
    lake = Lake(tmp_path)

    def job() -> Any:
        @sv.transform(requires={"t": [sv.unique("id")]})
        def pairs(s: Any, t: Any) -> Any:
            return s.left_join(t, s.k == t.n).select("k", "id")

        left = StaticSource(pa.table({"k": [1, 2]}), version=1, name="s")
        return pairs(left, lake.source()).write(DeltaSink(str(tmp_path / "out")))

    lake.add((1, 7, 1))
    job().refresh()
    lake.add((5, None, 1))  # type: ignore[arg-type]
    job().refresh()


def test_a_filtered_row_leaves_no_key(tmp_path) -> None:
    """The limit that the how-to states: row 1 never reached the sink."""
    lake = Lake(tmp_path)

    def job() -> Any:
        @sv.transform(requires={"t": [sv.unique("id")]})
        def good(t: Any) -> Any:
            return t.filter(_.v > 0)

        return good(lake.source()).write(DeltaSink(str(tmp_path / "out")))

    lake.add((1, 7, -1), (2, 8, 1))
    job().refresh()
    lake.held = lake.held[1:]
    lake.add((3, 7, 5))
    job().refresh()
    assert lake.out() == [2, 3]


@settings(
    max_examples=15, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(steps=st.lists(STEP, min_size=2, max_size=5))
def test_the_sink_never_has_a_key_twice(tmp_path_factory, steps) -> None:
    """Each step adds rows, may forget old ones, and may restart the job or stop
    it between its two writes. No row is lost."""
    lake = Lake(tmp_path_factory.mktemp("lake"))
    job, seen, stopped = lake.job(), set(), False

    def stop(*_args: Any, **_kw: Any) -> None:
        raise OSError("stopped")

    for i, (rows, forget, stops, restart) in enumerate(steps, 1):
        if restart:
            job = lake.job()
        new = [(10 * i + m, id_, v) for m, (id_, v) in enumerate(rows)]
        lake.held += new
        seen |= set(new)
        for _stop in range(stops):
            with pytest.MonkeyPatch.context() as m, contextlib.suppress(OSError):
                m.setattr(DeltaSink, "_write", stop)
                job.refresh()
            job = lake.job()
        job.refresh()
        out = [tuple(r.values()) for r in lake._stored("out").to_pylist()]
        assert len({r[1] for r in out}) == len(out)
        aside = set(lake.aside_rows())
        assert {*out, *aside} == seen
        stopped = stopped or stops > 0
        assert stopped or not aside & set(out)  # F625, amendment A
        if forget:
            lake.held = lake.held[len(lake.held) // 2 :]


def _sides(t: Any) -> Any:
    u = t.view()
    return t.join(u, t.n % 2 == u.n % 2).select(id=t.id, v=u.v)


HEALTHY = {
    "self-join": (sv.unique("id", "v"), _sides, [(1, 1, 2), (3, 3, 4)], (5, 1, 4)),
    "self-join in SQL": (
        sv.unique("id", "v"),
        lambda t: sv.sql(
            "SELECT x.id, y.v FROM t x JOIN t y ON x.n % 2 = y.n % 2", tables={"t": t}
        ),
        [(1, 1, 2), (3, 3, 4)],
        (5, 1, 4),
    ),
    "a query read twice": (
        sv.unique("id", "v"),
        lambda t: sv.sql(
            "WITH c AS (SELECT * FROM t) SELECT x.id, y.v FROM c x JOIN c y ON x.n >= y.n",
            tables={"t": t},
        ),
        [(1, 1, 2), (2, 3, 4)],
        (3, 3, 2),
    ),
    "fill_null": (
        sv.unique("v"),
        lambda t: t.fill_null({"v": 0}),
        [(1, 1, None), (2, 2, 5)],
        (3, 3, 0),
    ),
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("shape", HEALTHY)
def test_a_value_that_is_no_key_of_the_source_stops_nothing(tmp_path, engine, shape):
    """Two rows of the source, or a filled NULL, look like a stored key of it."""
    key, query, rows, new = HEALTHY[shape]
    lake = Lake(tmp_path)
    for r in rows:
        lake.add(r)

    def job() -> Any:
        @sv.transform(requires={"t": [key]})
        def node(t: Any) -> Any:
            return query(t)

        return node(lake.source()).write(DeltaSink(str(tmp_path / "out")))

    job().refresh(engine=engine)
    lake.add(new)
    assert job().refresh(engine=engine).outcome == "ok"


def test_only_a_column_passed_on_as_it_is_has_an_origin():
    from sverify.contracts import _origin

    zero: Any = 0

    t = ibis.table({"a": "int64", "b": "int64", "xs": "array<int64>"}, name="t")
    assert _origin(t.fill_null({"b": zero}).op(), "a") == ("t", "a")
    assert _origin(t.fill_null({"b": zero}).op(), "b") is None
    assert _origin(t.select("a", "b").fill_null(zero).op(), "a") is None
    assert _origin(t.unnest("xs").op(), "xs") is None
    assert _origin(t.unnest("xs").op(), "a") == ("t", "a")
    assert _origin(t.filter(t.a > 0).drop("b").distinct().op(), "a") == ("t", "a")


VALUES = [
    (pa.duration("us"), 5_000_001),
    (pa.duration("us"), -1),
    (pa.duration("ns"), 5_000),
    (pa.list_(pa.duration("us")), [5, None]),
    (pa.struct([("$cursor", pa.int64())]), {"$cursor": 5}),
    (pa.map_(pa.string(), pa.float64()), [("a", float("nan")), ("b", float("inf"))]),
]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(("dtype", "value"), VALUES, ids=[f"{t}-{v}" for t, v in VALUES])
def test_a_value_json_has_no_form_for_is_set_aside_and_read_back(tmp_path, engine, dtype, value):
    """#6286: the refresh stopped with a `TypeError`, or the restart couldn't read the row."""
    if engine == "spark" and not pa.types.is_map(dtype):
        pytest.skip("Spark takes no table with a duration or a struct (`spark_type`)")
    schema = pa.schema([("n", pa.int64()), ("v", pa.int64()), ("x", dtype)])
    bad = pa.table([[1, 2], [0, 0], pa.array([value, None], dtype)], schema=schema)
    good = pa.table([[3], [1], pa.nulls(1, dtype)], schema=schema)
    held = [pa.concat_tables([bad, good])]
    for row in bad.to_pylist():  # the identity by which a restart knows the row again
        back = _quarantine.decode_row(_quarantine.encode_row(row))
        assert _quarantine._key(back) == _quarantine._key(row)

    def job(limit: int) -> Any:
        @sv.transform(requires={"t": [_.v > limit]}, on_violation="quarantine")
        def node(t: Any) -> Any:
            return t.select("n", "v")  # sverify has no type for a duration that is read

        def query(since: Any) -> pa.Table:
            return held[0] if since is None else held[0].slice(0, 0)

        source = from_query(query, cursor_on="n", name="t", schema=schema)
        return node(source).write(DeltaSink(str(tmp_path / "out")))

    def aside(node: Any) -> list[Any]:
        rows = node.quarantined()
        return sorted(map(repr, rows.select(schema.names).cast(schema).to_pylist()))

    first = job(0)
    if engine == "spark":  # it compares no maps (ruling 669, amendment A)
        with pytest.raises(UnsupportedError, match=r"column `x` \(map<.*on_violation"):
            first.refresh(engine=engine)
        return
    first.refresh(engine=engine)
    want = sorted(map(repr, bad.to_pylist()))
    assert aside(first) == want

    held[0] = good  # the only copies are in the quarantine table now
    again = job(0)
    again.refresh(engine=engine)
    assert aside(again) == want
