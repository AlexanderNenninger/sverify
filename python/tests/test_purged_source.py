"""A stored node resumes over a source that no longer returns its old rows
(#5369, ruling 533): a stored row is only replaced where the view still gives
it on what the source returned at the start."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.errors import PostconditionError, PreconditionError
from sverify.io import Batch, DeltaSink, DeltaSource, Source, from_query
from sverify.nodes import SinkKept

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

DAY = datetime(2026, 11, 3)


class Rows:
    """A table whose owner adds rows with a greater `k` and purges old ones."""

    def __init__(self, *ks: int) -> None:
        self.ks = list(ks)

    def purge(self, *ks: int) -> None:
        self.ks = [k for k in self.ks if k not in ks]

    def since(self, k: int | None) -> pa.Table:
        ks = [x for x in self.ks if k is None or x > k]
        return pa.table(
            {
                "k": pa.array(ks, pa.int64()),
                "par": pa.array([x % 2 for x in ks], pa.int64()),
                "ts": pa.array([DAY + timedelta(hours=x) for x in ks], pa.timestamp("us")),
            }
        )


class Own(Source):
    """A source of one's own that restores, over the same rows."""

    def __init__(self, rows: Rows) -> None:
        super().__init__("events", assumes="k only grows")
        self.rows = rows

    def read(self, since: Any) -> Batch | None:
        new = self.rows.since(since)
        if not new.num_rows and since is not None:
            return None
        return Batch(table=new, cursor=max(new["k"].to_pylist(), default=since))

    def restore(self, cursor: Any) -> Any:
        table = self.rows.since(None)
        return table.filter(pa.array([k <= cursor for k in table["k"].to_pylist()]))


def query(rows: Rows) -> Source:
    return from_query(rows.since, cursor_on="k", name="events")


def totals(e: Any) -> Any:
    return e.group_by("par").aggregate(s=e.k.sum(), n=e.count())


def daily(e: Any) -> Any:
    return e.group_by(e.ts.truncate("D").name("day")).aggregate(n=e.count())


def few(e: Any) -> Any:
    t = e.group_by("par").aggregate(n=e.count())
    return t.filter(t.n < 4)


def middle(e: Any) -> Any:
    return e.group_by("par").aggregate(m=e.k.max(), l=e.k.min())


def running(e: Any) -> Any:
    w = ibis.window(group_by=e.par, order_by=e.k)
    return e.mutate(so_far=e.k.sum().over(w)).select("k", "par", "so_far")


def kinds(e: Any) -> Any:
    return e.select("par").distinct()


def odd(e: Any) -> Any:
    return e.filter(e.par == 1).select("k")


def average(e: Any) -> Any:
    return e.group_by("par").aggregate(a=e.k.mean())


def held(path: Path) -> list[tuple[Any, ...]]:
    return sorted(tuple(r.values()) for r in DeltaTable(str(path)).to_pyarrow_table().to_pylist())


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("node", [totals, running], ids=lambda f: f.__name__)
def test_every_engine_compares(tmp_path: Path, engine: str, node: Any) -> None:
    rows, out = Rows(1, 2, 3, 4), tmp_path / "out"

    def start() -> Any:
        return query(rows).pipe(node).write(DeltaSink(str(out)))

    start().refresh(engine=engine)
    before = held(out)
    rows.purge(1, 3)
    rows.ks.append(6)  # the group whose rows are all there
    start().refresh(engine=engine)
    after = held(out)
    assert [r for r in after if r not in before]
    rows.ks.append(7)
    with pytest.raises(SinkKept, match="events no longer returns rows"):
        start().refresh(engine=engine)
    assert held(out) == after


@pytest.mark.parametrize("source", [query, Own])
@pytest.mark.parametrize("node", [totals, middle, running], ids=lambda f: f.__name__)
def test_a_group_whose_rows_were_purged_is_kept(tmp_path: Path, source: Any, node: Any) -> None:
    rows, out = Rows(1, 2, 3, 4), tmp_path / "out"

    def start() -> Any:
        return source(rows).pipe(node).write(DeltaSink(str(out)))

    start().refresh()
    before, version = held(out), DeltaTable(str(out)).version()
    rows.purge(1, 2, 3)
    rows.ks.append(5)
    job = start()
    for _ in range(2):  # again in the same process, too
        with pytest.raises(SinkKept, match="events no longer returns rows"):
            job.refresh()
    assert (held(out), DeltaTable(str(out)).version()) == (before, version)
    # The other group's rows are all there: it goes on.
    rows.ks[:] = [2, 4, 6]
    start().refresh()
    assert [r for r in held(out) if r not in before]


def test_the_error_has_the_stored_rows_and_its_message_none(tmp_path: Path) -> None:
    rows, out = Rows(1, 2, 3, 4), str(tmp_path / "out")
    query(rows).pipe(totals).write(DeltaSink(out)).refresh()
    rows.ks[:] = [5]
    with pytest.raises(SinkKept) as e:
        query(rows).pipe(totals).write(DeltaSink(out)).refresh()
    assert e.value.rows is not None
    assert e.value.rows.to_pylist() == [{"par": 1, "s": 4, "n": 2}]
    assert "'s': 4" not in str(e.value)


def test_without_a_restart_the_purge_changes_nothing(tmp_path: Path) -> None:
    rows, out = Rows(1, 2, 3, 4), tmp_path / "out"
    job = query(rows).pipe(totals).write(DeltaSink(str(out)))
    job.refresh()
    rows.ks[:] = [5]
    job.refresh()
    assert held(out) == [(0, 6, 2), (1, 9, 3)]


@pytest.mark.parametrize("source", [query, Own])
def test_a_rolling_window_goes_on_at_each_start(tmp_path: Path, source: Any) -> None:
    """Days that nothing touches any more stay as they are."""
    rows, out = Rows(*range(48)), tmp_path / "out"
    for k in range(48, 144, 12):
        source(rows).pipe(daily).write(DeltaSink(str(out))).refresh()
        rows.ks += range(k, k + 12)
        rows.purge(*range((k // 24 - 1) * 24))
    source(rows).pipe(daily).write(DeltaSink(str(out))).refresh()
    assert held(out) == [(DAY + timedelta(days=d), 24) for d in range(6)]


def test_a_group_that_the_purge_makes_visible_is_found(tmp_path: Path) -> None:
    """`n < 4` hid a group of four; one of its rows is left (#5172)."""
    rows, out = Rows(1, 3, 5, 7, 2), tmp_path / "out"
    query(rows).pipe(few).write(DeltaSink(str(out))).refresh()
    assert held(out) == [(0, 1)]
    rows.purge(1, 3, 5)
    rows.ks.append(9)
    with pytest.raises(SinkKept):
        query(rows).pipe(few).write(DeltaSink(str(out))).refresh()
    assert held(out) == [(0, 1)]


def test_a_distinct_value_that_returns_changes_nothing(tmp_path: Path) -> None:
    """An insert of a value that is stored leaves the sink right as it is."""
    rows, out = Rows(1, 2, 3, 4), tmp_path / "out"
    query(rows).pipe(kinds).write(DeltaSink(str(out))).refresh()
    rows.ks[:] = [4, 7]
    query(rows).pipe(kinds).write(DeltaSink(str(out))).refresh()
    assert held(out) == [(0,), (1,)]


class Edited(Own):
    """Its owner's edits come as changes: rows added and rows removed."""

    removed: tuple[int, ...] = ()

    def read(self, since: Any) -> Batch | None:
        new = self.rows.since(since)
        if since is None or not self.removed:
            return super().read(since)
        gone, self.removed = Rows(*self.removed).since(None), ()
        cursor = max(new["k"].to_pylist(), default=since)
        return Batch(table=new, deletes=gone, kind="changes", cursor=cursor)


def test_a_delete_of_a_distinct_value_that_was_purged_is_refused(tmp_path: Path) -> None:
    rows, out = Rows(1, 2, 3, 4), tmp_path / "out"
    Edited(rows).pipe(kinds).write(DeltaSink(str(out))).refresh()
    rows.purge(1, 3)
    rows.ks.append(5)
    source = Edited(rows)
    node = source.pipe(kinds).write(DeltaSink(str(out)))
    node.refresh()  # the value returns
    rows.purge(5)
    source.removed = (5,)
    with pytest.raises(SinkKept):
        node.refresh()
    assert held(out) == [(0,), (1,)]


def test_a_distinct_value_the_sink_lacks_is_refused(tmp_path: Path) -> None:
    """A row that arrived below the cursor: the sink would go on without it."""
    rows, out = Rows(2, 4), tmp_path / "out"
    query(rows).pipe(kinds).write(DeltaSink(str(out))).refresh()
    rows.ks[:] = [1, 2, 4, 5]
    with pytest.raises(SinkKept):
        query(rows).pipe(kinds).write(DeltaSink(str(out))).refresh()


def test_a_total_that_comes_out_as_the_stored_one_is_refused(tmp_path: Path) -> None:
    """2 + 4 is stored; both are purged and 6 arrives, where 12 is right."""
    rows, out = Rows(2, 4), tmp_path / "out"

    def total(e: Any) -> Any:
        return e.group_by("par").aggregate(s=e.k.sum())

    query(rows).pipe(total).write(DeltaSink(str(out))).refresh()
    rows.ks[:] = [6]
    with pytest.raises(SinkKept):
        query(rows).pipe(total).write(DeltaSink(str(out))).refresh()
    assert held(out) == [(0, 6)]


def near(e: Any) -> Any:
    hours = (-ibis.interval(hours=4), ibis.interval(hours=0))
    w = ibis.window(group_by=e.par, order_by=e.ts, range=hours)
    return e.mutate(s=e.k.sum().over(w)).select("k", "par", "ts", "s")


def test_a_bounded_frame_reaches_only_the_rows_it_reads(tmp_path: Path) -> None:
    """Row 22 reads the rows from 18 on, and a running total every one."""
    rows, out, runs = Rows(*range(0, 22, 2)), tmp_path / "out", tmp_path / "runs"
    query(rows).pipe(near).write(DeltaSink(str(out))).refresh()
    query(rows).pipe(running).write(DeltaSink(str(runs))).refresh()
    rows.purge(0, 2, 4, 6, 8)
    rows.ks.append(22)
    query(rows).pipe(near).write(DeltaSink(str(out))).refresh()
    before = held(out)
    assert [(r[0], r[3]) for r in before][-2:] == [(20, 54), (22, 60)]
    assert before[0][0] == 0
    with pytest.raises(SinkKept):
        query(rows).pipe(running).write(DeltaSink(str(runs))).refresh()
    rows.purge(10, 12, 14, 16, 18, 20)
    rows.ks.append(24)  # reads 20, which is gone
    with pytest.raises(SinkKept):
        query(rows).pipe(near).write(DeltaSink(str(out))).refresh()
    assert held(out) == before


def test_an_average_can_hide_the_purge(tmp_path: Path) -> None:
    """A documented limit, not the right result: 2, 4 and 6 average 4, and so
    does 4 alone, so the check passes and the next average is wrong."""
    rows, out = Rows(2, 4, 6), tmp_path / "out"
    query(rows).pipe(average).write(DeltaSink(str(out))).refresh()
    rows.ks[:] = [4, 10]
    query(rows).pipe(average).write(DeltaSink(str(out))).refresh()
    assert held(out) == [(0, 7.0)]  # right: (2 + 4 + 6 + 10) / 4 = 5.5


@pytest.mark.parametrize("how", ["inner", "semi"])
def test_a_join_is_compared_by_its_key(tmp_path: Path, how: Any) -> None:
    facts, out = str(tmp_path / "facts"), tmp_path / "out"
    write_deltalake(
        facts,
        pa.table({"par": pa.array([0, 1], pa.int64()), "id": pa.array([10, 11], pa.int64())}),
        configuration={"delta.enableChangeDataFeed": "true"},
    )
    rows = Rows(1, 2)

    @sv.transform()
    def joined(facts: Any, events: Any) -> Any:
        j = facts.join(events, facts.par == events.par, how=how)
        return j.select("par", "id") if how == "semi" else j.select("par", "id", "k")

    def start() -> Any:
        return joined(DeltaSource(facts), query(rows)).write(DeltaSink(str(out)))

    start().refresh()
    before = held(out)
    rows.purge(1)
    more = pa.table({"par": pa.array([1], pa.int64()), "id": pa.array([12], pa.int64())})
    write_deltalake(facts, more, mode="append")
    with pytest.raises(SinkKept):
        start().refresh()
    assert held(out) == before


@pytest.mark.parametrize("how", ["inner", "left"])
def test_a_join_with_a_list_beside_its_key(tmp_path: Path, how: Any) -> None:
    """Maintained by its deltas, and computed as a whole."""
    facts, out = str(tmp_path / "facts"), tmp_path / "out"
    lists = pa.array([[1, 2], [3]], pa.list_(pa.int64()))
    write_deltalake(facts, pa.table({"par": pa.array([0, 1], pa.int64()), "l": lists}))
    rows = Rows(1, 2, 3)

    @sv.transform()
    def joined(events: Any, facts: Any) -> Any:
        return events.join(facts, events.par == facts.par, how=how).select("k", "par", "l")

    def start() -> Any:
        return joined(query(rows), DeltaSource(facts)).write(DeltaSink(str(out)))

    def stored() -> Any:
        return sorted(DeltaTable(str(out)).to_pyarrow_table().to_pylist(), key=lambda r: r["k"])

    start().refresh()
    rows.ks.append(4)
    start().refresh()
    before = stored()
    assert [r["l"] for r in before] == [[3], [1, 2], [3], [1, 2]]
    rows.purge(1)
    rows.ks.append(5)
    with pytest.raises(SinkKept):
        start().refresh()
    assert stored() == before


def test_a_join_without_its_key_goes_on_and_says_so(tmp_path: Path) -> None:
    facts, out = str(tmp_path / "facts"), tmp_path / "out"
    write_deltalake(
        facts,
        pa.table({"par": pa.array([0, 1], pa.int64()), "id": pa.array([10, 11], pa.int64())}),
        configuration={"delta.enableChangeDataFeed": "true"},
    )
    rows = Rows(1, 2)

    @sv.transform()
    def joined(facts: Any, events: Any) -> Any:
        return facts.join(events, facts.par == events.par).select("id", "k")

    joined(DeltaSource(facts), query(rows)).write(DeltaSink(str(out))).refresh()
    rows.ks[:] = [2, 4]
    report = joined(DeltaSource(facts), query(rows)).write(DeltaSink(str(out))).refresh()
    assert "the view doesn't output the join's key" in str(report.nodes[0].started)
    assert held(out) == [(10, 2), (10, 4), (11, 1)]


def _sql(text: str) -> Any:
    return lambda u, t: sv.sql(text, tables={"u": u, "events": t})


STOPS, GOES_ON = SinkKept, None
AFTER_A_PURGE: dict[str, tuple[Any, Any]] = {
    "semi": (lambda u, t: u.semi_join(t, u.par == t.par).select("id"), STOPS),
    "semi with its key": (lambda u, t: u.semi_join(t, u.par == t.par), STOPS),
    "anti": (lambda u, t: u.anti_join(t, u.par == t.par).select("id"), STOPS),
    "in": (_sql("SELECT id FROM u WHERE par IN (SELECT par FROM events)"), STOPS),
    "not exists": (
        _sql("SELECT id FROM u WHERE NOT EXISTS (SELECT 1 FROM events e WHERE e.par = u.par)"),
        STOPS,
    ),
    "left join": (lambda u, t: u.left_join(t, u.par == t.par).select("id", "k"), STOPS),
    "intersect": (lambda u, t: u.select("par").intersect(t.select("par")), STOPS),
    "except": (lambda u, t: u.select("par").difference(t.select("par")), STOPS),
    "distinct values": (lambda u, t: t.group_by("par").agg(n=t.k.nunique()), STOPS),
    "distinct": (lambda u, t: t.select("par").distinct(), GOES_ON),
    "union": (lambda u, t: u.select("par").union(t.select("par"), distinct=True), GOES_ON),
    "inner join": (lambda u, t: u.join(t, u.par == t.par).select("id", "k"), GOES_ON),
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("shape", AFTER_A_PURGE)
def test_a_purged_key_that_comes_back(tmp_path: Path, shape: str, engine: str) -> None:
    """#6284: the sink ends as a running job's, or the refresh stops and leaves it. A
    semi join without its key stored the match a second time."""
    query_, refused = AFTER_A_PURGE[shape]
    facts = str(tmp_path / "facts")
    pars = pa.array([0, 1, 2], pa.int64())
    write_deltalake(
        facts,
        pa.table({"par": pars, "id": pa.array([10, 11, 12], pa.int64())}),
        configuration={"delta.enableChangeDataFeed": "true"},
    )

    @sv.transform()
    def both(u: Any, events: Any) -> Any:
        return query_(u, events)

    @sv.transform()
    def alone(events: Any) -> Any:
        return query_(None, events)

    def job(rows: Rows, out: str) -> Any:
        source = query(rows)
        one = shape.startswith("distinct")
        node = alone(source) if one else both(DeltaSource(facts, name="u"), source)
        return node.write(DeltaSink(str(tmp_path / out)))

    whole, rows = Rows(1, 2), Rows(1, 2)
    running = job(whole, "running")
    running.refresh(engine=engine)
    job(rows, "out").refresh(engine=engine)
    before = held(tmp_path / "out")

    rows.purge(1)
    job(rows, "out").refresh(engine=engine)  # brings no new row, so it stops nothing
    assert held(tmp_path / "out") == before

    whole.ks.append(5)  # par 1 again
    rows.ks.append(5)
    running.refresh(engine=engine)
    if refused is None:
        job(rows, "out").refresh(engine=engine)
        assert held(tmp_path / "out") == held(tmp_path / "running")
        return
    with pytest.raises(refused, match="no longer returns"):
        job(rows, "out").refresh(engine=engine)
    assert held(tmp_path / "out") == before


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("how", ["semi", "anti"])
def test_a_semi_join_with_its_key_goes_on_with_another(
    tmp_path: Path, how: Any, engine: str
) -> None:
    facts, out = str(tmp_path / "facts"), tmp_path / "out"
    write_deltalake(
        facts,
        pa.table({"par": pa.array([1, 0], pa.int64()), "id": pa.array([10, 11], pa.int64())}),
        configuration={"delta.enableChangeDataFeed": "true"},
    )

    @sv.transform()
    def node(u: Any, events: Any) -> Any:
        return u.join(events, u.par == events.par, how=how).select("par", "id")

    def job(rows: Rows) -> Any:
        return node(DeltaSource(facts, name="u"), query(rows)).write(DeltaSink(str(out)))

    rows = Rows(1)
    job(rows).refresh(engine=engine)
    assert held(out) == ([(1, 10)] if how == "semi" else [(0, 11)])
    rows.ks[:] = [2]  # par 1 is purged, par 0 is new
    job(rows).refresh(engine=engine)
    assert held(out) == ([(0, 11), (1, 10)] if how == "semi" else [])


def test_a_row_of_its_own_is_not_compared(tmp_path: Path) -> None:
    rows, out = Rows(1, 2, 3), tmp_path / "out"
    query(rows).pipe(odd).write(DeltaSink(str(out))).refresh()
    rows.ks[:] = [5]
    query(rows).pipe(odd).write(DeltaSink(str(out))).refresh()
    assert held(out) == [(1,), (3,), (5,)]


def test_a_table_source_is_not_compared(tmp_path: Path) -> None:
    """Its deletes say what left."""
    table, out = str(tmp_path / "in"), tmp_path / "out"
    write_deltalake(
        table, Rows(1, 2, 3, 4).since(None), configuration={"delta.enableChangeDataFeed": "true"}
    )

    def start() -> Any:
        return DeltaSource(table).pipe(totals).write(DeltaSink(str(out)))

    start().refresh()
    DeltaTable(table).delete("k < 4")
    write_deltalake(table, Rows(5).since(None), mode="append")
    start().refresh()
    assert held(out) == [(0, 4, 1), (1, 5, 1)]


CAP = sv.max_rows(3)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("ensured", [True, False])
def test_a_row_cap_counts_the_stored_rows(tmp_path: Path, ensured: bool, engine: str) -> None:
    """#6285: a restarted job stored more rows than its proved cap allows."""

    @sv.transform(requires={"events": [CAP]}, ensures=[CAP] if ensured else [])
    def node(events: Any) -> Any:
        return events.select("k")

    rows, out = Rows(1, 2), tmp_path / "out"

    def start() -> Any:
        return node(query(rows)).write(DeltaSink(str(out)))

    start().refresh(engine=engine)
    rows.ks[:] = [2, 3]
    job = start()
    started = str(job.refresh(engine=engine).nodes[0].started)
    assert held(out) == [(1,), (2,), (3,)]
    assert ("max_rows(3): checked on the rows each batch changes" in started) == ensured
    rows.ks.append(4)
    if not ensured:  # the cap is about what the source returns
        assert job.refresh(engine=engine).outcome == "ok"
        assert len(held(out)) == 4
        return
    with pytest.raises(PostconditionError, match=r"proved from max_rows\(3\) on events"):
        job.refresh(engine=engine)
    with pytest.raises(PostconditionError):
        start().refresh(engine=engine)
    assert held(out) == [(1,), (2,), (3,)]


def test_a_node_that_reads_the_sink_counts_the_stored_rows(tmp_path: Path) -> None:
    """The sink holds more rows than the source's cap, which bounds the source alone. A
    node that reads the sink may not take the cap for proved."""

    @sv.transform(requires={"events": [CAP]})
    def node(events: Any) -> Any:
        return events.select("k")

    @sv.transform(requires={"node": [CAP]}, ensures=[CAP])
    def below(node: Any) -> Any:
        return node.select("k")

    rows, out = Rows(1, 2), tmp_path / "out"

    def start() -> Any:
        stored = node(query(rows)).write(DeltaSink(str(out), name="node"))
        return below(stored).write(DeltaSink(str(tmp_path / "below")))

    sv.group(start()).refresh()
    rows.ks[:] = [2, 3]
    job = start()
    sv.group(job).refresh()
    rows.ks.append(4)
    with pytest.raises((PostconditionError, PreconditionError)):
        sv.group(job).refresh()
    assert len(held(tmp_path / "below")) <= 3


def test_a_cap_that_the_plan_gives_needs_no_check(tmp_path: Path) -> None:
    @sv.transform(requires={"events": [CAP]}, ensures=[sv.max_rows(1)])
    def node(events: Any) -> Any:
        return events.aggregate(n=events.count())

    rows, out = Rows(1, 2), tmp_path / "out"
    node(query(rows)).write(DeltaSink(str(out))).refresh()
    rows.ks.append(3)
    report = node(query(rows)).write(DeltaSink(str(out))).refresh()
    assert "checked on the rows" not in str(report.nodes[0].started)
    assert held(out) == [(3,)]


def test_a_sink_that_holds_more_rows_than_the_cap_is_refused(tmp_path: Path) -> None:
    """The cap is in no record, so it is counted at the restart too."""

    @sv.transform(requires={"events": [sv.max_rows(9)]})
    def loose(events: Any) -> Any:
        return events.select("k")

    @sv.transform(requires={"events": [sv.max_rows(2)]}, ensures=[sv.max_rows(2)])
    def tight(events: Any) -> Any:
        return events.select("k")

    rows, out = Rows(1, 2, 3), tmp_path / "out"
    loose(query(rows)).write(DeltaSink(str(out))).refresh()
    rows.purge(1)
    with pytest.raises(PostconditionError, match="max_rows"):
        tight(query(rows)).write(DeltaSink(str(out))).refresh()
    assert held(out) == [(1,), (2,), (3,)]


@pytest.mark.parametrize("key", ["max_rows", "unique"])
def test_a_whole_guarantee_added_over_expired_buckets_is_checked(tmp_path: Path, key: str) -> None:
    """#4596: a guarantee added at a restart was proved from a cap that the final
    buckets in the sink don't meet."""
    src, out = str(tmp_path / "in"), tmp_path / "out"
    feed = {"delta.enableChangeDataFeed": "true"}

    def at(*hours: int) -> pa.Table:
        ts = pa.array([DAY + timedelta(hours=h) for h in hours], pa.timestamp("us"))
        return pa.table({"ts": ts})

    def job(cap: int, *ensures: Any) -> Any:
        needs = [sv.arrives_within("ts", timedelta(hours=2)), sv.max_rows(cap)]

        @sv.transform(requires={"samples": needs}, ensures=list(ensures))
        def hourly(samples: Any) -> Any:
            n = samples.count()
            return samples.group_by(samples.ts.truncate("h").name("hour")).aggregate(n=n)

        return hourly(DeltaSource(src, name="samples")).write(DeltaSink(str(out)))

    write_deltalake(src, at(0, 4), configuration=feed)
    first = job(2)
    first.refresh()
    DeltaTable(src).delete("ts < '2026-11-03 01:00:00'")
    write_deltalake(src, at(5), mode="append")
    first.refresh()
    assert len(held(out)) == 3
    if key == "unique":  # of the bucket: it needs no precondition
        assert job(2, sv.unique("hour")).refresh().outcome == "ok"
        return
    with pytest.raises(PostconditionError, match="max_rows"):
        job(2, sv.max_rows(2)).refresh()
    assert len(held(out)) == 3
    # #4516: a limit that the stored rows still meet, and a later batch breaks.
    capped = job(3, sv.max_rows(3))
    started = str(capped.refresh().nodes[0].started)
    assert "max_rows(3): checked on the rows each batch changes" in started
    write_deltalake(src, at(6), mode="append")
    for again in (capped, job(3, sv.max_rows(3))):
        with pytest.raises(PostconditionError, match=r"max_rows\(3\)"):
            again.refresh()
        assert len(held(out)) == 3
