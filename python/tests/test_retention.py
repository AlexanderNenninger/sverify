"""Retention by watermark (#294): `arrives_within` on a source, checked on
every batch, and a view over time buckets of it that drops the final buckets
from its state (`sverify._retention`, `analysis/Sverify/Analysis/Retention.lean`)."""

import itertools
import math
import random
import shutil
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

import ibis
import ibis.expr.datatypes as dt
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED
from _pipelines import recomputed
from sverify import incremental
from sverify._meta import WEIGHT
from sverify._retention import by_time_bucket, could_drop, held_final
from sverify._state import arrow_of
from sverify.engine import written_plan
from sverify.errors import CompositionError, PostconditionError, PreconditionError
from sverify.ibis_substrait import to_substrait_json
from sverify.io import (
    Changes,
    Contract,
    DeltaSink,
    DeltaSource,
    Sink,
    StaticSource,
    from_files,
    from_query,
    sink_from,
)
from sverify.nodes import SinkKept

T0 = datetime(2026, 11, 3)
SCHEMA = pa.schema([("host", pa.string()), ("ts", pa.timestamp("us")), ("cpu", pa.int64())])
CDF = {"delta.enableChangeDataFeed": "true"}
BOUNDS = [_.ts >= datetime(2000, 1, 1), _.ts < datetime(2100, 1, 1), _.cpu.notnull()]


def samples(rows) -> pa.Table:
    """`(host, ts, cpu)` rows, `ts` in minutes after `T0`."""
    return pa.table(
        {
            "host": [h for h, _, _ in rows],
            "ts": [T0 + timedelta(minutes=m) for _, m, _ in rows],
            "cpu": [c for _, _, c in rows],
        },
        schema=SCHEMA,
    )


def rollup(lateness=timedelta(hours=2), bucket=lambda ts: ts.truncate("h")):
    late = [] if lateness is None else [sv.arrives_within("ts", lateness)]

    @sv.transform(requires={"samples": [*late, *BOUNDS]})
    def hourly(samples):
        return samples.group_by(["host", bucket(samples.ts).name("bucket")]).aggregate(
            n=samples.count(), cpu=samples.cpu.sum(), peak=samples.cpu.max()
        )

    return hourly


def view(node):
    assert node._stage is not None
    return node._stage.view


def state_rows(node) -> int:
    return arrow_of(view(node).state).num_rows


class Recorder(Sink):
    """A sink that applies each change to its rows, and keeps what the view
    retires."""

    keeps_retired = True

    def __init__(self, name="rollup"):
        super().__init__(name)
        self.rows: Counter = Counter()

    def write(self, change):
        if change.replace:
            self.rows = Counter()
        self.rows.update(tuple(r.values()) for r in change.inserts.to_pylist())
        self.rows.subtract(tuple(r.values()) for r in change.deletes.to_pylist())
        self.rows = +self.rows

    def sorted(self):
        return sorted(self.rows.elements(), key=repr)


def arrivals(out) -> str:
    """How a node's refresh checked `arrives_within`."""
    assert out.report is not None
    [found] = [p for p in out.report.preconditions if p.condition.startswith("arrives_within")]
    return found.source


def full(node, src):
    return sorted(recomputed(node, src), key=repr)


# -- the state stays bounded --------------------------------------------------


@pytest.mark.slow
@pytest.mark.parametrize("engine", PROFILED)
def test_a_long_stream_keeps_its_state_bounded(engine):
    src = StaticSource(samples([("a", m, 1) for m in range(0, 60, 10)]), name="samples")
    node = src.pipe(rollup())
    node.refresh(engine=engine)
    bound = math.ceil(2 / 1) + 1
    sizes = []
    # Twelve hours of samples, every ten minutes: the state reaches its bound
    # after three, and each later hour retires a bucket per host. Spark, some
    # 20 times slower per refresh, refreshes once an hour, on the hour, where
    # the watermark meets a bucket's end;
    # `test_retention_matches_a_full_recompute` refreshes its open buckets again.
    minutes = range(60, 60 * 12, 10)
    batch = []
    for minute in minutes:
        batch += [("a", minute, 1), ("b", minute, 2)]
        if engine == "spark" and minute % 60 and minute != minutes[-1]:
            continue
        src.apply(Changes(inserts=samples(batch)))
        batch = []
        entry = node.refresh(engine=engine)["hourly"]
        (report,) = entry.retention
        assert report.open <= report.bound == bound
        sizes.append(state_rows(node))
    # Two hosts, at most `bound` buckets each, after twelve hours of samples.
    assert max(sizes) <= 2 * bound
    assert sizes[-1] == 2 * bound
    # The latest sample is at 11:50: buckets up to 8:50 are final.
    assert view(node).retired_through == T0 + timedelta(hours=8, minutes=50)


def test_the_report_counts_open_and_retired_buckets():
    src = StaticSource(samples([("a", m, 1) for m in range(0, 300, 30)]), name="samples")
    node = src.pipe(rollup())
    entry = node.refresh()["hourly"]
    (report,) = entry.retention
    # Latest 4:30, watermark 2:30: buckets 0:00 and 1:00 are final. Rows: the
    # three open buckets, in the state and in the state per group.
    assert (report.open, report.retired, report.bound, report.rows) == (3, 2, 3, 6)
    assert report.watermark == T0 + timedelta(hours=2, minutes=30)
    assert "3 bucket(s) open (bound 3), 2 retired" in str(entry)
    assert [
        r[1] for r in sorted(map(tuple, (r.values() for r in node.to_arrow().to_pylist())))
    ] == [T0 + timedelta(hours=h) for h in (2, 3, 4)]


def test_the_summary_shows_open_and_retired_buckets():
    src = StaticSource(samples([("a", m, 1) for m in range(0, 300, 30)]), name="samples")
    node = src.pipe(rollup())
    node.refresh()
    # 5:30 moves the watermark to 3:30: bucket 2:00 is final, 5:00 opens.
    src.apply(Changes(inserts=samples([("a", 330, 1)])))
    line = node.refresh()["hourly"].summary()
    assert "\n" not in line
    assert line.endswith("bucket: 3/3 bucket(s) open, 1 retired")
    assert "requires checked on 1 row(s)" in line


@pytest.mark.slow
@pytest.mark.parametrize(
    ("lateness", "bound"),
    [
        (timedelta(0), 1),
        (timedelta(minutes=30), 2),
        (timedelta(minutes=90), 3),
        (timedelta(hours=2), 3),
    ],
)
def test_the_bound_is_lateness_over_width_plus_one(lateness, bound):
    src = StaticSource(samples([("a", 0, 1)]), name="samples")
    node = src.pipe(rollup(lateness))
    node.refresh()
    rng = random.Random(7)
    latest, most = 0, 0
    for _step in range(200):
        latest += rng.randrange(0, 25)
        wm = latest - lateness / timedelta(minutes=1)
        ts = [rng.uniform(max(wm, 0), latest) for _ in range(3)]
        rows = [("a", t, 1) for t in ts] + [("a", latest, 1)]
        src.apply(Changes(inserts=samples(rows)))
        (report,) = node.refresh()["hourly"].retention
        assert report.bound == bound
        assert report.open <= bound
        most = max(most, report.open)
    assert most == bound


# -- the precondition ---------------------------------------------------------


@pytest.mark.parametrize("engine", PROFILED)
def test_a_late_row_is_rejected(engine):
    src = StaticSource(samples([("a", m, 1) for m in range(0, 300, 30)]), name="samples")
    node = src.pipe(rollup())
    node.refresh(engine=engine)
    before = (sorted(map(repr, node.to_arrow().to_pylist())), node.versions)
    # The watermark is 2:30; a row at 2:00 is late, one at 2:30 is not.
    src.apply(Changes(inserts=samples([("a", 120, 5)])))
    with pytest.raises(
        PreconditionError,
        match=r"1 inserted row\(s\) of samples violate "
        r"arrives_within\(ts, 2h\): ts before the watermark 2026-11-03 02:30",
    ):
        node.refresh(engine=engine)
    assert (sorted(map(repr, node.to_arrow().to_pylist())), node.versions) == before


@pytest.mark.parametrize("hours", [(1,), (1, 2), (2, 1)])
def test_an_expired_row_is_counted_once(tmp_path, hours):
    """Each `arrives_within` on the column judges the row; the node lost one (#5872)."""
    late = [sv.arrives_within("ts", timedelta(hours=h)) for h in hours]

    @sv.transform(requires={"samples": [*late, *BOUNDS]})
    def hourly(samples):
        return samples.group_by(samples.ts.truncate("h").name("bucket")).aggregate(
            n=samples.count()
        )

    rows = [("a", m, 1) for m in range(0, 300, 30)]
    src = StaticSource(samples(rows), name="samples")
    sink = DeltaSink(str(tmp_path / "out"))
    node = src.pipe(hourly).write(sink)
    node.refresh()
    src.apply(Changes(deletes=samples([rows[0]])))
    node.refresh()
    record = sink.contract()
    assert record is not None and record.retention is not None
    assert record.retention["expired"] == view(node).expired_rows == 1


def test_a_delete_from_a_node_without_final_buckets_is_no_expiry():
    """The node applies it, so the report names no final bucket (#5872)."""

    @sv.transform(requires={"samples": [sv.arrives_within("ts", timedelta(hours=1))]})
    def same(samples):
        return samples.select("host", "ts")

    rows = [("a", m, 1) for m in range(0, 300, 30)]
    src = StaticSource(samples(rows), name="samples")
    node = src.pipe(same)
    node.refresh()
    src.apply(Changes(deletes=samples([rows[0]])))
    assert "expired" not in arrivals(node.refresh()["same"])
    assert node.to_arrow().num_rows == len(rows) - 1


def test_a_delete_in_a_final_bucket_is_an_expiry():
    rows = [("a", m, 1) for m in range(0, 300, 30)]
    src = StaticSource(samples(rows), name="samples")
    sink = Recorder()
    node = src.pipe(rollup()).write(sink)
    node.refresh()
    kept = sink.sorted()
    # The latest is 4:30 and the watermark 2:30: the hours before 2:00 are
    # final, so deleting the row at 0:00 is the source's retention.
    src.apply(Changes(deletes=samples([rows[0]])))
    out = node.refresh()["rollup"]
    assert arrivals(out).endswith("1 expired row(s) deleted from final buckets")
    assert sink.sorted() == kept
    # The row at 2:00 is before the watermark, in the hour that is still open.
    src.apply(Changes(deletes=samples([rows[4]])))
    with pytest.raises(PreconditionError, match=r"1 deleted row\(s\) of samples .* not final yet"):
        node.refresh()
    assert sink.sorted() == kept


@sv.transform(
    requires={
        "samples": [*BOUNDS, _.cpu.between(0, 1000), sv.arrives_within("ts", timedelta(hours=2))]
    }
)
def loads(samples):
    """`reruns_vary` holds for a double sum beside a MAX. This one can't vary: `cpu * 0.1`
    is a decimal, so the engine adds it exactly."""
    hour = samples.ts.truncate("h")
    by = samples.group_by(host=samples.host, hour=hour)
    return by.aggregate(load=(samples.cpu * 0.1).sum(), top=samples.cpu.max())


@pytest.mark.parametrize("batch_first", [False, True], ids=["retried", "moved on"])
def test_a_lost_acknowledgement_leaves_a_sink_that_alone_holds_retired_rows(batch_first):
    """The sink can't be read back, and nothing else has its retired rows, so the job
    goes on from its own write rather than stop at every refresh (#5896)."""

    class Durable(Recorder):
        record, lose = None, False

        def contract(self, version=None):
            return self.record

        def write(self, change):
            assert not (change.replace and self.rows), "the retired rows would be lost"
            super().write(change)
            self.record = change.contract
            if self.lose:
                self.lose = False
                raise OSError("connection reset after the commit")

    rows = [("a", m, m) for m in range(0, 300, 30)]
    src, sink = StaticSource(samples(rows), name="samples"), Durable()
    node = src.pipe(loads).write(sink)
    node.refresh()
    assert view(node).reruns_vary and not view(node).stored_rows_vary
    assert view(node).retired_through is not None
    sink.lose = True
    src.apply(Changes(inserts=samples([("a", 330, 7)])))
    with pytest.raises(OSError, match="after the commit"):
        node.refresh()
    if not batch_first:
        assert [w.mode for w in node.refresh().writes] == ["skipped"]
    src.apply(Changes(inserts=samples([("a", 390, 9)])))
    node.refresh()
    rows_held: list[Any] = sink.sorted()
    held = [(hour.hour, top) for _host, hour, _load, top in rows_held]
    assert held == [(0, 30), (1, 90), (2, 150), (3, 210), (4, 270), (5, 7), (6, 9)]


def test_without_a_view_that_retires_every_early_delete_is_an_expiry():
    rows = [("a", m, 1) for m in range(0, 300, 30)]
    src = StaticSource(samples(rows), name="samples")
    node = src.pipe(rollup()).write(sink_from(lambda change: None, name="rollup"))
    node.refresh()
    src.apply(Changes(deletes=samples([rows[4]])))
    node.refresh()
    # The view keeps every bucket and applies the delete.
    assert sorted(map(tuple, (r.values() for r in node.to_arrow().to_pylist()))) == full(node, src)


def test_null_times_are_rejected():
    rows = samples([("a", 0, 1)])
    nulls = rows.set_column(1, "ts", pa.array([None], pa.timestamp("us")))
    with pytest.raises(PreconditionError, match="ts is NULL"):
        StaticSource(pa.concat_tables([rows, nulls]), name="samples").pipe(rollup()).refresh()
    src = StaticSource(rows, name="samples")
    node = src.pipe(rollup())
    node.refresh()
    src.apply(Changes(inserts=nulls))
    with pytest.raises(PreconditionError, match="ts is NULL; the batch was rejected"):
        node.refresh()


def test_arrives_within_needs_a_timestamp_and_no_negative_lateness():
    with pytest.raises(ValueError, match="lateness of 0 or more"):
        sv.arrives_within("ts", timedelta(hours=-1))

    @sv.transform(requires={"t": [sv.arrives_within("cpu", "PT1H")]})
    def keep(t):
        return t

    with pytest.raises(ValueError, match="not a timestamp"):
        StaticSource(samples([("a", 0, 1)]), name="t").pipe(keep).refresh()


def test_verify_does_not_prove_lateness():
    report = sv.verify(
        "select * from t", tables={"t": SCHEMA}, ensures=[sv.arrives_within("ts", "PT1H")]
    )
    assert report.verdict == sv.Verdict.UNPROVED
    assert report.ensures[0].value == "lateness is checked on a source's batches"


# -- equality with a full recompute --------------------------------------------


def random_stream(seed, batches=40, expire=False):
    """Batches that respect a lateness of 2 h: every insert and delete at or
    after the latest time seen before the batch, minus 2 h. With `expire`,
    batches also delete rows of the final hours (the source's retention)."""
    rng = random.Random(seed)
    first = [(rng.choice("ab"), m, rng.randrange(100)) for m in range(0, 240, 20)]
    live = list(first)
    latest = max(m for _h, m, _c in first)
    out = []
    for _step in range(batches):
        wm = latest - 120
        top = latest + rng.randrange(0, 45)
        ins = [
            (rng.choice("abc"), rng.randrange(wm, top + 1), rng.randrange(100))
            for _ in range(rng.randrange(4))
        ]
        late_enough = [r for r in live if r[1] >= wm]
        dels = rng.sample(late_enough, min(len(late_enough), rng.randrange(3)))
        # Hours that end at or before the watermark are final.
        final = [r for r in live if r[1] < (wm // 60) * 60 and r not in dels]
        if expire and final:
            dels += rng.sample(final, min(len(final), rng.randrange(3)))
        for d in dels:
            live.remove(d)
        live += ins
        if ins:
            latest = max(latest, *(m for _h, m, _c in ins))
        out.append((ins, dels))
    return first, out


@pytest.mark.slow
@pytest.mark.parametrize(
    ("engine", "seed", "expire"),
    [
        *itertools.product(DUCKDB_POLARS, range(4), [False, True]),
        # Some 20 times slower: one stream without the source's expiries, one with.
        ("spark", 2, False),
        ("spark", 3, True),
    ],
)
def test_retention_matches_a_full_recompute(engine, seed, expire):
    first, stream = random_stream(seed, expire=expire)
    src = StaticSource(samples(first), name="samples")
    # Every row inserted, less the deletes after the watermark: what the
    # sink holds when the source expires rows of final buckets.
    history = StaticSource(samples(first), name="samples")
    sink = Recorder()
    node = src.pipe(rollup()).write(sink)
    node.refresh(engine=engine)
    retired = 0
    for ins, dels in stream:
        latest = max(view(node).pipeline.latest.values())
        wm = (latest - T0) / timedelta(minutes=1) - 120
        src.apply(Changes(inserts=samples(ins), deletes=samples(dels)))
        history.apply(
            Changes(inserts=samples(ins), deletes=samples([d for d in dels if d[1] >= wm]))
        )
        entry = node.refresh(engine=engine)["rollup"]
        retired += entry.retention[0].retired
        want = full(node, history)
        # The sink has every bucket; the state the open ones.
        assert sink.sorted() == want
        cut = view(node).retired_through
        kept = sorted((r for r in want if cut is None or r[1] > cut), key=repr)
        state = sorted(map(tuple, (r.values() for r in node.to_arrow().to_pylist())), key=repr)
        assert state == kept
    assert retired > 0


@pytest.mark.slow
def test_a_bucket_expression_with_an_offset():
    src = StaticSource(samples([("a", m, 1) for m in range(0, 240, 5)]), name="samples")
    sink = Recorder()
    bucket = lambda ts: ts.bucket(minutes=15, offset=sv_minutes(5))  # noqa: E731
    node = src.pipe(rollup(timedelta(minutes=30), bucket)).write(sink)
    (report,) = node.refresh()["rollup"].retention
    assert (report.bound, report.open) == (3, 3)
    for m in range(240, 400, 5):
        src.apply(Changes(inserts=samples([("a", m, 1)])))
        node.refresh()
    assert sink.sorted() == full(node, src)
    assert state_rows(node) <= 3


def sv_minutes(n):
    return ibis.interval(minutes=n)


@pytest.mark.parametrize(
    ("scale", "bucket", "kept"),
    [
        (9, lambda ts: ts.truncate("s"), True),
        (9, lambda ts: ts.bucket(minutes=15, offset=sv_minutes(5)), True),
        (6, lambda ts: ts.truncate("s"), True),
        (6, lambda ts: ts.bucket(seconds=1, offset=ibis.interval(milliseconds=500)), True),
        (0, lambda ts: ts.truncate("s"), True),
        (0, lambda ts: ts.bucket(minutes=15, offset=sv_minutes(5)), True),
        (0, lambda ts: ts.bucket(seconds=1, offset=ibis.interval(milliseconds=500)), False),
        (3, lambda ts: ts.bucket(milliseconds=1500), True),
        (0, lambda ts: ts.bucket(milliseconds=1500), False),
    ],
)
def test_a_bucket_of_a_flooring_cast_is_kept_only_where_no_edge_moves(scale, bucket, kept):
    """X24: a cast of an instant to a naive timestamp of seconds or milliseconds
    floors the time (D61). Where a bucket's edge is not a whole second or
    millisecond, a row floors into an earlier bucket than its own time, which
    retention could already have retired."""
    from sverify._retention import _bucket

    t = ibis.table({"ts": dt.Timestamp(timezone="UTC", scale=9)}, name="t")
    key = bucket(t.ts.cast(dt.Timestamp(scale=scale))).op()
    b = _bucket(key)
    assert (not isinstance(b, str)) == kept, b
    if not kept:
        assert "floors the time past a bucket's edge" in b


# -- sinks and restarts --------------------------------------------------------


def test_a_sink_that_rewrites_whole_tables_turns_retention_off():
    written = []
    src = StaticSource(samples([("a", m, 1) for m in range(0, 300, 30)]), name="samples")
    node = src.pipe(rollup()).write(sink_from(written.append, name="rollup"))
    (report,) = node.refresh()["rollup"].retention
    assert report.off is not None and "may rewrite its whole table" in report.off
    assert state_rows(node) == 5


def test_an_aggregate_under_a_projection_retires_its_buckets():
    """#394: a projection over the aggregate reads only its own row, though
    its fields lead into the aggregate's reductions."""

    @sv.transform(requires={"samples": [sv.arrives_within("ts", "PT2H"), *BOUNDS]})
    def percent(samples):
        g = samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
            peak=samples.cpu.max()
        )
        return g.filter(g.peak >= 0).select("host", "bucket", pct=g.peak / 10)

    src = StaticSource(samples([("a", m, 1) for m in range(0, 300, 30)]), name="samples")
    sink = Recorder("percent")
    node = src.pipe(percent).write(sink)
    (report,) = node.refresh()["percent"].retention
    assert report.off is None
    assert (report.open, report.retired) == (3, 2)
    src.apply(Changes(inserts=samples([("a", 330, 5)])))
    (report,) = node.refresh()["percent"].retention
    assert report.retired == 1
    assert sink.sorted() == full(node, src)


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (lambda t: t.filter(t.cpu > 0), "not an aggregate"),
        (lambda t: t.group_by(m=t.ts.truncate("M")).aggregate(n=t.count()), "no fixed width"),
        (lambda t: t.group_by("host").aggregate(n=t.count()), "no GROUP BY key"),
    ],
)
def test_views_retention_does_not_apply_to_say_why(body, reason):
    @sv.transform(requires={"samples": [sv.arrives_within("ts", "PT2H"), *BOUNDS]})
    def other(samples):
        return body(samples)

    src = StaticSource(samples([("a", m, 1) for m in range(0, 300, 30)]), name="samples")
    (report,) = src.pipe(other).refresh()["other"].retention
    assert report.off is not None and reason in report.off


@pytest.mark.slow
def test_a_delta_sink_keeps_the_retired_buckets_across_a_restart(tmp_path):
    uri = str(tmp_path / "samples")
    write_deltalake(
        uri,
        samples([("a", m, 1) for m in range(0, 300, 10)]),
        configuration={"delta.enableChangeDataFeed": "true"},
    )
    out = str(tmp_path / "rollup")

    def job():
        return DeltaSource(uri).pipe(rollup()).write(DeltaSink(out))

    node = job()
    node.refresh()
    for m in range(300, 600, 10):
        write_deltalake(uri, samples([("a", m, 1), ("b", m, 3)]), mode="append")
        (report,) = node.refresh()["rollup"].retention
        assert report.open <= 3 and state_rows(node) <= 6
    stored = sorted(map(tuple, (r.values() for r in DeltaSource(out).snapshot().table.to_pylist())))
    assert stored == sorted(recomputed(node, DeltaSource(uri)))
    # A restarted job resumes from the sink, drops the final buckets again,
    # and goes on with the watermark of the source.
    write_deltalake(uri, samples([("a", 600, 1)]), mode="append")
    again = job()
    entry = again.refresh()["rollup"]
    assert entry.started is not None and entry.started.startswith("resumed from")
    (report,) = entry.retention
    assert report.retired > 0 and report.open == 3 and state_rows(again) == 5
    stored = sorted(map(tuple, (r.values() for r in DeltaSource(out).snapshot().table.to_pylist())))
    assert stored == sorted(recomputed(again, DeltaSource(uri)))
    write_deltalake(uri, samples([("a", 400, 1)]), mode="append")
    with pytest.raises(PreconditionError, match="violate arrives_within"):
        again.refresh()


def test_a_pipeline_reports_retention_without_nodes():
    from sverify.incremental import Pipeline

    src = StaticSource(samples([("a", m, 1) for m in range(0, 300, 30)]), name="samples")
    con = sv.connect()
    pipe = Pipeline(con)
    table = pipe.source("samples", src)
    v = pipe.view("hourly", rollup()(table))
    assert v.retention is not None and v.retention.bound == 3
    src.apply(Changes(inserts=samples([("a", 300, 1)])))
    report = pipe.refresh()
    (r,) = report.retention
    assert (r.node, r.column, r.open, r.retired) == ("hourly", "bucket", 3, 3)
    assert "retention hourly.bucket" in str(report)


# -- postconditions over the buckets the sink keeps (ruling 468) ---------------

LATE = sv.arrives_within("ts", timedelta(hours=2))


def _hourly_view(name, requires, ensures):
    """A rollup per hour, counting rows."""

    def body(samples):
        return samples.group_by(samples.ts.truncate("h").name("bucket")).aggregate(
            n=samples.count()
        )

    body.__name__ = name
    return sv.transform(requires={"samples": [LATE, *requires, *BOUNDS]}, ensures=ensures)(body)


def test_a_row_bound_proved_from_the_source_keeps_every_bucket():
    """#4305: `max_rows(2)` on the source proves `max_rows(2)` of the hourly
    rollup. An expiry deletes hour 0 while a new hour arrives; a sink that
    kept hour 0 would hold three rows."""
    capped = _hourly_view("capped", [sv.max_rows(2)], [sv.max_rows(2)])
    src = StaticSource(samples([("a", 0, 1), ("a", 240, 1)]), name="samples")
    rec = Recorder("capped")
    node = src.pipe(capped).write(rec)
    (report,) = node.refresh()["capped"].retention
    assert view(node).guarantees and view(node).retention is None
    assert report.off is not None and "max_rows(2)" in report.off
    src.apply(Changes(inserts=samples([("a", 300, 1)]), deletes=samples([("a", 0, 1)])))
    node.refresh()
    assert len(rec.sorted()) == 2


def test_a_row_wise_postcondition_over_a_bounded_source_keeps_its_retention():
    counted = _hourly_view("counted", [sv.max_rows(3)], [_.n >= 1])
    rows = [("a", 0, 1), ("a", 240, 1)]
    src = StaticSource(samples(rows), name="samples")
    rec = Recorder("counted")
    node = src.pipe(counted).write(rec)
    node.refresh()
    assert view(node).retention is not None
    src.apply(Changes(inserts=samples([("a", 300, 1)]), deletes=samples([("a", 0, 1)])))
    node.refresh()
    counts = [n for _, n in rec.rows]
    assert len(counts) == 3 and min(counts) >= 1


def test_unique_buckets_over_a_keyed_source_keep_their_retention():
    """T4: `unique` on the grouping key holds for every input."""
    per_hour = _hourly_view("per_hour", [sv.unique("ts")], [sv.unique("bucket")])
    node = StaticSource(samples([("a", 0, 1)]), name="samples").pipe(per_hour)
    node.refresh()
    assert view(node).guarantees and view(node).retention is not None


def test_a_node_over_the_sink_proves_nothing_from_a_whole_source_bound(tmp_path):
    """Ruling 468 U6: `max_rows(2)` on the source bounds the live rollup, but
    the sink keeps hour 0 after the source expires it, so it can hold three
    rows. A node reading the sink can't prove `max_rows(2)` of it from the
    source's bound; a row-wise guarantee of the rollup still composes."""
    counted = _hourly_view("counted", [sv.max_rows(2)], [_.n >= 1])

    def hours(counted):
        return counted.aggregate(hours=counted.count())

    src = StaticSource(samples([("a", 0, 1), ("a", 240, 1)]), name="samples")
    stored = src.pipe(counted).write(DeltaSink(str(tmp_path / "counted")))
    with pytest.raises(CompositionError, match=r"max_rows\(2\)"):
        stored.pipe(sv.transform(requires={"counted": [sv.max_rows(2)]})(hours))
    node = stored.pipe(sv.transform(requires={"counted": [_.n >= 1]})(hours))
    sv.group(node).refresh()
    src.apply(Changes(inserts=samples([("a", 300, 1)]), deletes=samples([("a", 0, 1)])))
    sv.group(node).refresh()
    assert view(node).rows() == [(3,)]


def test_a_node_over_the_sink_proves_nothing_from_a_bound_on_a_contracted_input(tmp_path):
    """Ruling 468 U6, composed: the rollup reads a contracted `pre`, so its
    proof assumes `max_rows(2)` of `pre`'s placeholder, where no
    `arrives_within` is stated. The sink still keeps hour 0 after the
    source expires it, and a node reading the sink can't prove the bound."""

    @sv.transform(requires={"samples": [LATE, *BOUNDS, sv.max_rows(2)]}, ensures=[sv.max_rows(2)])
    def pre(samples):
        return samples.filter(_.cpu >= 0)

    @sv.transform(requires={"pre": [sv.max_rows(2)]}, ensures=[_.n >= 1])
    def counted(pre):
        return pre.group_by(pre.ts.truncate("h").name("bucket")).aggregate(n=pre.count())

    def hours(counted):
        return counted.aggregate(hours=counted.count())

    src = StaticSource(samples([("a", 0, 1), ("a", 240, 1)]), name="samples")
    stored = src.pipe(pre).pipe(counted).write(DeltaSink(str(tmp_path / "counted")))
    with pytest.raises(CompositionError, match=r"max_rows\(2\)"):
        stored.pipe(sv.transform(requires={"counted": [sv.max_rows(2)]})(hours))


def test_a_view_that_filters_no_group_names_no_final_bucket_without_a_row(tmp_path):
    """The source has no sample as old as the last final hour: nothing that
    the sink lacks says anything."""
    out = str(tmp_path / "rollup")
    _hourly_job(StaticSource(samples([("a", 300, 1)]), name="samples"), out).refresh()
    record = _sink_state(out)[1]
    assert record is not None and record.retention is not None
    assert record.retention["final_through"] is None


BUCKETS = {
    "date_trunc('second', ts)": lambda t: t.ts.truncate("s"),
    "date_trunc('minute', ts)": lambda t: t.ts.truncate("m"),
    "date_trunc('hour', ts)": lambda t: t.ts.truncate("h"),
    "date_trunc('day', ts)": lambda t: t.ts.truncate("D"),
    "time_bucket(INTERVAL 15 MINUTE, ts)": lambda t: t.ts.bucket(minutes=15),
    "time_bucket(INTERVAL 1 DAY, ts)": lambda t: t.ts.bucket(days=1),
}


@pytest.mark.parametrize("bucket", BUCKETS)
def test_a_query_in_sql_by_a_time_bucket_is_seen_in_its_plan(bucket) -> None:
    """Ruling 525, A3: the test on the plan is the wider one. It holds for
    each bucket that `could_drop` accepts, written in SQL or in Ibis."""
    t = ibis.table({"ts": "timestamp(6)", "cpu": "int64"}, name="t")
    text = f"SELECT {bucket} AS b, count(*) AS n FROM t GROUP BY 1"
    in_sql = sv.sql(text, tables={"t": t})
    assert by_time_bucket(written_plan(to_substrait_json(in_sql)))
    in_ibis = t.group_by(BUCKETS[bucket](t).name("b")).aggregate(n=t.count())
    assert could_drop(in_ibis, {"t": t.schema().to_pyarrow()})
    assert by_time_bucket(written_plan(to_substrait_json(in_ibis)))


def test_a_plan_without_a_time_bucket_is_none() -> None:
    t = ibis.table({"ts": "timestamp(6)", "cpu": "int64"}, name="t")
    for other in (t.group_by("cpu").aggregate(n=t.count()), t.select(b=t.ts.truncate("h"))):
        assert not by_time_bucket(written_plan(to_substrait_json(other)))


def test_only_a_node_by_a_time_bucket_could_have_dropped_some() -> None:
    types = {"host": "string", "ts": "timestamp(6)", "cpu": "int64", "at": "timestamp('UTC')"}
    t = ibis.table(types, name="t")
    schemas = {"t": t.schema().to_pyarrow()}
    hour = t.ts.truncate("h").name("hour")
    top = t.view().cpu.max().as_scalar()
    assert could_drop(t.group_by(hour).aggregate(n=t.count()), schemas)
    assert could_drop(t.group_by(hour).aggregate(n=t.count(), top=top), schemas)
    # 0.11 dropped the buckets of a time that a cast floors (#4475); this
    # release keeps them, and the sink may still hold some from then.
    floored = t.at.cast("timestamp(0)").bucket(milliseconds=1500).name("b")
    assert could_drop(t.group_by(floored).aggregate(n=t.count()), schemas)
    for other in (
        t.select("host", hour),
        t.group_by("host").aggregate(n=t.count()),
        t.group_by("host").aggregate(n=t.count(), top=top),
        t.group_by(t.ts.truncate("M").name("month")).aggregate(n=t.count()),
        "SELECT date_trunc('hour', ts) AS hour, count(*) AS n FROM t GROUP BY 1",
    ):
        assert not could_drop(other, schemas), other


def test_a_metric_that_reads_other_buckets_keeps_every_bucket():
    """Ruling 468 amendment A, item 1: a metric with a scalar subquery over
    the whole source makes a bucket's row depend on later rows, with no
    expiry. Such a view keeps every bucket, and the sink stays the full
    result."""

    @sv.transform(requires={"samples": [sv.arrives_within("ts", timedelta(hours=2)), *BOUNDS]})
    def shares(samples):
        total = samples.aggregate(z=samples.count()).z.as_scalar()
        return samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
            n=samples.count(), of=total
        )

    sink = Recorder()
    history = StaticSource(samples([("a", 0, 1), ("a", 300, 1)]), name="samples")
    node = history.pipe(shares).write(sink)
    node.refresh()
    history.apply(Changes(inserts=samples([("a", 360, 1)])))
    out = node.refresh()["rollup"]
    assert sink.sorted() == full(node, history)
    (report,) = out.retention
    assert report.off is not None and "other" in report.off


def test_the_open_bucket_bound_is_counted_in_integers():
    """`⌈lateness / width⌉ + 1` divides the spans exactly: a float quotient of
    two long spans rounds, and the bound came out wrong (#4322)."""
    from sverify._retention import Retention

    def bound(lateness: timedelta, width: timedelta) -> int:
        return Retention("t", "ts", lateness, "b", width).bound

    assert bound(timedelta(minutes=15), timedelta(minutes=5)) == 4
    assert bound(timedelta(minutes=16), timedelta(minutes=5)) == 5
    assert bound(timedelta(days=999_999_999), timedelta(microseconds=7)) == 12342857130514285716


def test_a_watermark_before_the_calendar_is_none():
    """A time near 0001-01-01 less the lateness falls before the calendar: no row
    is before that watermark and no bucket is final, so the watermark is None
    and nothing raises after a sink's commit (#4322)."""
    from sverify._retention import Retention

    r = Retention("t", "ts", timedelta(hours=1), "b", timedelta(hours=1))
    early = datetime(1, 1, 1, 0, 30)
    assert r.watermark(early) is None
    assert r.cutoff(early) is None
    assert r.watermark(T0) == T0 - timedelta(hours=1)
    assert r.cutoff(T0) == T0 - timedelta(hours=2)


def _arrivals_at(
    latest, change_ts, weights, views=1, width=timedelta(hours=1), origin=timedelta(0)
):
    """`Pipeline._arrivals` for one batch of source `t` whose largest `ts` so far is
    `latest`, with `views` views retiring hourly buckets of it."""
    from types import SimpleNamespace

    from sverify._quarantine import Judged
    from sverify._retention import Retention
    from sverify.incremental import Pipeline

    cond = sv.arrives_within("ts", timedelta(hours=1))
    spec = Retention("t", "ts", cond.lateness, "b", width, origin)
    retiring = [
        SimpleNamespace(
            name=f"v{i}", retention=spec, _retires=lambda: True, _final_latest=lambda: latest
        )
        for i in range(views)
    ]
    pipe = SimpleNamespace(
        requires={"t": [cond]},
        latest={("t", "ts"): latest},
        _views=retiring,
        _retiring=lambda t, col=None: retiring,
        _lateness=lambda t: [cond],
    )
    batch = pa.table(
        {"ts": pa.array(change_ts, pa.timestamp("us")), "__weight": pa.array(weights, pa.int64())}
    )
    # A stand-in with the attributes `_arrivals` reads, not a `Pipeline`.
    pipe._judged = lambda t, ch, moves: Judged(ch, *[ch.slice(0, 0)] * 3)
    return Pipeline._arrivals(pipe, {"t": batch})  # pyrefly: ignore[bad-argument-type]


def test_a_batch_near_the_calendars_first_day_is_checked_without_raising():
    """The watermark and the cutoff before 0001-01-01 are none: an on-time insert
    passes, with one view or two, and the report says there is no watermark (#4322)."""
    early = datetime(1, 1, 1, 0, 30)
    for views in (1, 2):
        (found,), *_ = _arrivals_at(early, [datetime(1, 1, 1, 0, 40)], [1], views)
        assert "no watermark yet" in found.source


def test_an_old_delete_in_an_open_bucket_is_rejected_near_the_calendars_first_day():
    """At 01:30 with an hour's lateness the watermark is 00:30 and no hourly bucket
    is final: a delete at 00:10 is in an open bucket, not an expiry (#4322)."""
    with pytest.raises(PreconditionError, match="not final yet"):
        _arrivals_at(datetime(1, 1, 1, 1, 30), [datetime(1, 1, 1, 0, 10)], [-1])


def test_an_offset_bucket_before_the_calendars_first_day_is_not_final():
    from sverify._retention import Retention

    r = Retention("t", "ts", timedelta(0), "b", timedelta(minutes=15), timedelta(minutes=5))
    assert r.final_before(datetime(1, 1, 1, 0, 16)) == datetime.min


def test_the_bound_of_the_largest_lateness():
    """`arrives_within` takes `timedelta.max`; its bucket bound is computed without
    leaving timedelta's range (#4322)."""
    from sverify._retention import Retention

    lateness = sv.arrives_within("ts", timedelta.max).lateness
    assert Retention("t", "ts", lateness, "b", timedelta(hours=1)).bound == 24000000001


def test_a_recompute_keeps_the_state_per_group_bounded(monkeypatch):
    """#4424: a source that serves a whole snapshot makes the view recompute,
    which reads every group, the final ones too. The state per group keeps
    only the open buckets, though the watermark doesn't move."""
    from sverify.io._source import SourceBatch

    @sv.transform(requires={"samples": [sv.arrives_within("ts", timedelta(hours=2)), *BOUNDS]})
    def hourly(samples):
        return samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
            n=samples.count(), cpu=samples.cpu.sum()
        )

    src = StaticSource(samples([("a", m, 1) for m in range(0, 600, 10)]), name="samples")
    sink = Recorder()
    node = src.pipe(hourly).write(sink)
    node.refresh()
    v = view(node)
    assert v.linear is not None and v.groups is not None
    assert arrow_of(v.groups).num_rows == 3
    src.apply(Changes(inserts=samples([("a", 590, 2)])))  # an open hour; the latest stays
    with monkeypatch.context() as m:
        m.setattr(
            src,
            "changes",
            lambda since, until=None: SourceBatch.from_snapshot(
                since, src.version, src.snapshot().table, why="a whole snapshot"
            ),
        )
        (report,) = node.refresh()["rollup"].retention
    assert arrow_of(v.groups).num_rows == 3
    assert report.rows == 3 + 3  # the state, and the state per group
    assert sink.sorted() == full(node, src)
    src.apply(Changes(inserts=samples([("a", 595, 1)])))
    node.refresh()
    assert sink.sorted() == full(node, src)


def test_each_node_decides_its_own_expiry():
    """#4422: at watermark 02:30, deleting the 02:05 row is an expiry for a
    15-minute view and a delete in an open bucket for an hourly one. Each
    node decides for its own view: the 15-minute node applies the batch and
    keeps its final bucket, the hourly node rejects it."""
    lateness = timedelta(minutes=30)
    rows = [("a", m, 1) for m in range(0, 185, 5)]
    src = StaticSource(samples(rows), name="samples")
    quarter, hour = Recorder(), Recorder()
    by_quarter = src.pipe(rollup(lateness, lambda ts: ts.bucket(minutes=15))).write(quarter)
    hourly = src.pipe(rollup(lateness)).write(hour)
    both = sv.group(by_quarter, hourly)
    both.refresh()
    before = quarter.sorted(), hour.sorted()
    src.apply(Changes(deletes=samples([("a", 125, 1)])))
    with pytest.raises(PreconditionError, match="not final yet"):
        both.refresh()
    assert (quarter.sorted(), hour.sorted()) == before
    assert view(by_quarter).versions == {"samples": src.version}
    assert view(hourly).versions == {"samples": src.version - 1}


def test_a_batch_counts_each_copy_of_a_row():
    """#4423: two identical rows arrive as one entry of weight 2 (or -2);
    the expired, late and NULL counts are of rows, not entries."""
    from sverify._retention import Retention, check_batch
    from sverify._weighted import weighted

    cond = sv.arrives_within("ts", timedelta(hours=1))
    latest = T0 + timedelta(hours=5)

    def batch(rows, weight):
        return weighted(samples(rows), weight)

    hourly = Retention("samples", "ts", cond.lateness, "b", timedelta(hours=1))
    _, expired, _ = check_batch(batch([("a", 0, 1)], -2), cond, latest, [(hourly, latest)])
    assert expired == [2]
    found, _, _ = check_batch(batch([("a", 0, 1)], 3), cond, latest)
    assert found is not None and found.late == 3


def _stored(out):
    return sorted(map(tuple, (r.values() for r in DeltaSource(out).snapshot().table.to_pylist())))


def test_a_foreign_delta_write_keeps_the_retired_buckets(tmp_path):
    """#4302: a write by another writer forces the sink's replacement, from a
    state that no longer holds the retired buckets; they stay in the sink."""
    uri = str(tmp_path / "samples")
    write_deltalake(uri, samples([("a", m, 1) for m in range(0, 300, 10)]), configuration=CDF)
    out = str(tmp_path / "rollup")
    node = DeltaSource(uri).pipe(rollup()).write(DeltaSink(out))
    node.refresh()
    write_deltalake(uri, samples([("a", m, 1) for m in range(300, 420, 10)]), mode="append")
    (report,) = node.refresh()["rollup"].retention
    assert report.retired > 0
    before = _stored(out)
    # Another writer touches an open bucket's row (#966: the sink is replaced).
    from deltalake import DeltaTable

    DeltaTable(out).update({"n": "n + 100"}, predicate=f"bucket = '{T0 + timedelta(hours=6)}'")
    write_deltalake(uri, samples([("a", 420, 1)]), mode="append")
    node.refresh()
    after = _stored(out)
    retired = [r for r in before if r[1] < T0 + timedelta(hours=4)]
    assert retired and set(retired) <= set(after)
    assert after == sorted(recomputed(node, DeltaSource(uri)))


def test_a_context_rollup_keeps_its_buckets_in_a_delta_sink(tmp_path):
    """#4302: a view that reads the clock replaces its sink on every run;
    it retires no bucket, so the sink keeps every bucket."""

    @sv.transform(requires={"samples": [sv.arrives_within("ts", timedelta(hours=2)), *BOUNDS]})
    def daily(samples):
        return (
            samples.group_by(["host", samples.ts.truncate("h").name("bucket")])
            .aggregate(n=samples.count())
            .mutate(today=ibis.today())
        )

    uri = str(tmp_path / "samples")
    write_deltalake(uri, samples([("a", m, 1) for m in range(0, 300, 10)]), configuration=CDF)
    out = str(tmp_path / "rollup")
    node = DeltaSource(uri).pipe(daily).write(DeltaSink(out))
    node.refresh()
    node.refresh()
    assert {r[1] for r in _stored(out)} == {T0 + timedelta(hours=h) for h in range(5)}


def _hourly_job(src, out, app_id=None):
    return src.pipe(rollup()).write(DeltaSink(out, app_id=app_id))


def _sink_state(out):
    rows = sorted(map(tuple, (r.values() for r in DeltaSource(out).snapshot().table.to_pylist())))
    return rows, DeltaSource(out).contract()


@pytest.mark.parametrize("kind", ["query", "files"])
def test_a_node_with_final_buckets_resumes_after_another_of_its_source(tmp_path, kind):
    """One job, started again for each run, with two nodes over one source: the
    second one stopped at each start with new rows, as if its source had lost
    the version its sink recorded."""
    rows = [("a", m, 1) for m in range(0, 300, 10)]

    def job():
        held = samples(rows)

        def since(at):
            return held if at is None else held.filter(pc.field("ts") > at)

        if kind == "query":
            source = from_query(since, cursor_on="ts", name="samples")
        else:
            (tmp_path / "in").mkdir(exist_ok=True)
            for row in rows:
                pq.write_table(samples([row]), tmp_path / "in" / f"{row[1]}.parquet")
            source = from_files(str(tmp_path / "in"), name="samples")
        beside = source.pipe(lambda samples: samples.select("host", "ts"))
        return sv.group(
            beside.write(DeltaSink(str(tmp_path / "beside"))),
            _hourly_job(source, str(tmp_path / "rollup")),
        )

    job().refresh()
    for minute in (300, 360, 420):
        rows.append(("a", minute, 1))
        started = [str(n.started) for n in job().refresh().nodes]
        assert all(s.startswith("resumed from") for s in started), started
    assert len(_sink_state(str(tmp_path / "rollup"))[0]) == 8
    # Left out of a run, it lags behind the version that the source restores, and
    # goes on from its own record (#5358).
    rows.append(("a", 480, 1))
    job().nodes[0].refresh()
    assert "caught up from its own record" in str(job().refresh().nodes[1].started)
    assert len(_sink_state(str(tmp_path / "rollup"))[0]) == 9


@pytest.mark.parametrize("engine", PROFILED)
def test_a_restart_that_cannot_resume_keeps_the_final_buckets(tmp_path, engine):
    """#4303, ruling 464: the source no longer serves the version the sink
    recorded, and the sink holds final buckets the source expired; the
    restart refuses to rebuild, and the sink and its record stay."""
    out = str(tmp_path / "rollup")
    rows = [("a", m, 1) for m in range(0, 300, 10)]
    src = StaticSource(samples(rows), name="samples")
    node = _hourly_job(src, out)
    node.refresh(engine=engine)
    # An expiry: hour 0 is final, and the source drops it.
    src.apply(Changes(deletes=samples([r for r in rows if r[1] < 60])))
    node.refresh(engine=engine)
    before = _sink_state(out)
    assert T0 in {r[1] for r in before[0]}
    # The record names the final buckets (ruling 464, amendment A).
    record = before[1]
    assert record is not None
    assert record.retention == {
        "column": "bucket",
        "final_through": "2026-11-03T01:00:00",
        "final_before": "2026-11-03T02:00:00",
        "expired": 6,
    }
    # A crash; the source moves on and serves only its new version.
    later = [r for r in rows if r[1] >= 60] + [("a", 300, 1)]
    again = StaticSource(samples(later), name="samples", version=src.version + 1)
    with pytest.raises(ValueError, match="final buckets") as e:
        _hourly_job(again, out).refresh(engine=engine)
    assert "rollup" in str(e.value) and "bucket" in str(e.value)
    assert _sink_state(out) == before


@pytest.mark.parametrize("app_id", [None, "sverify:renamed"])
@pytest.mark.parametrize("change", ["update", "delete", "restore"])
def test_an_outside_change_of_the_sink_keeps_the_final_buckets(tmp_path, change, app_id):
    """#4595: another writer changes rows of the sink after its last record,
    so the job can't resume from it; the record still names final buckets,
    and each restart refuses to rebuild over them."""
    out = str(tmp_path / "rollup")
    rows, version = _expired_sink(out)
    table = DeltaTable(out)
    if change == "restore":
        table.restore(table.version() - 1)
    elif change == "delete":
        table.delete("bucket = '2026-11-03 04:00:00'")
    else:
        table.update({"n": "n + 1"}, predicate="bucket = '2026-11-03 04:00:00'")
    # The version restored holds the record's rows, so no row changed (#5516):
    # it is the source's version that the job can't resume from.
    why = "cannot resume from it" if change == "restore" else "another writer changed its rows"
    held = DeltaSource(out).snapshot()
    assert T0 in held.table["bucket"].to_pylist()
    again = StaticSource(rows, name="samples", version=version + 1)
    for _again in range(2):
        with pytest.raises(SinkKept, match=why) as e:
            _hourly_job(again, out, app_id=app_id).refresh()
        assert "final buckets of bucket, through 2026-11-03T01:00:00" in str(e.value)
        if change != "restore":
            assert "delete them from the source too" in str(e.value)
        assert DeltaSource(out).snapshot().version == held.version


@pytest.mark.parametrize("change", ["optimize", "properties"])
def test_a_job_resumes_past_an_outside_commit_that_changes_no_row(tmp_path, change):
    """#4595's check doesn't stop maintenance by another writer."""
    out = str(tmp_path / "rollup")
    rows, version = _expired_sink(out)
    src = StaticSource(rows, name="samples", version=version)
    first = _hourly_job(src, out)
    first.refresh()
    src.apply(Changes(inserts=samples([("a", 300, 1)])))
    first.refresh()  # a second file
    table = DeltaTable(out)
    if change == "optimize":
        assert table.optimize.compact()["numFilesRemoved"] > 1
    else:
        table.alter.set_table_properties({"delta.logRetentionDuration": "interval 40 days"})
    held = sorted(map(str, DeltaSource(out).snapshot().table.to_pylist()))
    node = _hourly_job(src, out)
    assert str(node.refresh().nodes[-1].started).startswith("resumed from")
    src.apply(Changes(inserts=samples([("a", 360, 1)])))
    node.refresh()
    now = sorted(map(str, DeltaSource(out).snapshot().table.to_pylist()))
    assert set(held) < set(now) and len(now) == len(held) + 1


def _changed_job(src, out):
    """`_hourly_job` with another plan: the same rows, one more filter."""

    @sv.transform(requires={"samples": [sv.arrives_within("ts", timedelta(hours=2)), *BOUNDS]})
    def hourly(samples):
        kept = samples.filter(samples.cpu >= 0)
        return kept.group_by(["host", kept.ts.truncate("h").name("bucket")]).aggregate(
            n=kept.count(), cpu=kept.cpu.sum(), peak=kept.cpu.max()
        )

    return src.pipe(hourly).write(DeltaSink(out))


def _expired_sink(out, expire=True):
    """A sink with final buckets, whose source expired hour 0 when `expire`;
    and the source's rows and version as the record has them."""
    rows = [("a", m, 1) for m in range(0, 300, 10)]
    src = StaticSource(samples(rows), name="samples")
    node = _hourly_job(src, out)
    node.refresh()
    if expire:
        src.apply(Changes(deletes=samples([r for r in rows if r[1] < 60])))
        rows = [r for r in rows if r[1] >= 60]
    else:
        src.apply(Changes(inserts=samples([("a", 300, 1)])))
        rows = [*rows, ("a", 300, 1)]
    node.refresh()
    return samples(rows), src.version


def test_a_changed_plan_after_an_expiry_keeps_the_final_buckets(tmp_path):
    """Ruling 464 amendment B: the recorded versions load, but the source no
    longer holds the rows of hour 0, so computing the new plan would drop it."""
    out = str(tmp_path / "rollup")
    rows, version = _expired_sink(out)
    before = _sink_state(out)
    with pytest.raises(ValueError, match="expired 6 of their rows") as e:
        _changed_job(StaticSource(rows, name="samples", version=version), out).refresh()
    assert "the plan changed" in str(e.value) and "earlier version" not in str(e.value)
    assert _sink_state(out) == before


def test_a_changed_plan_without_an_expiry_computes_again(tmp_path):
    """Ruling 464 B4: the source kept every row, so the recompute is complete."""
    out = str(tmp_path / "rollup")
    rows, version = _expired_sink(out, expire=False)
    record = _sink_state(out)[1]
    assert record is not None and record.retention is not None
    assert record.retention["expired"] == 0 and record.retention["final_through"] is not None
    entry = _changed_job(StaticSource(rows, name="samples", version=version), out).refresh()
    assert entry["rollup"].started is not None and "the plan changed" in entry["rollup"].started
    fresh = str(tmp_path / "fresh")
    _changed_job(StaticSource(rows, name="samples", version=version), fresh).refresh()
    assert _sink_state(out)[0] == _sink_state(fresh)[0]


@pytest.mark.parametrize("change", ["max_rows", "no arrives_within"])
def test_a_view_that_keeps_every_bucket_records_what_was_dropped_before(tmp_path, change):
    """#5136: the contract changes and the plan doesn't, so the node resumes
    and drops no bucket any more. Its sink still holds the one the source
    expired: the record keeps saying so, and a changed plan is refused."""
    out = str(tmp_path / "rollup")
    rows, version = _expired_sink(out)
    before = _sink_state(out)[1]
    assert before is not None and before.retention is not None
    assert before.retention["expired"] == 6
    src = StaticSource(rows, name="samples", version=version)
    node = src.pipe(_stopped(change)).write(DeltaSink(out))
    entry = node.refresh()["rollup"]
    assert entry.started is not None and entry.started.startswith("resumed from"), entry.started
    assert view(node).retention is None
    src.apply(Changes(inserts=samples([("a", 301, 1)])))
    write = node.refresh()["rollup"].write
    assert write is not None and write.mode == "merge"
    held, now = _sink_state(out)
    assert now is not None and now.epoch > before.epoch
    assert now.retention == before.retention
    left = StaticSource(
        pa.concat_tables([rows, samples([("a", 301, 1)])]), name="samples", version=src.version
    )
    with pytest.raises(ValueError, match="expired 6 of their rows"):
        _changed_job(left, out).refresh()
    assert _sink_state(out) == (held, now)


def _stopped(change):
    """`rollup`'s plan under a contract that keeps every bucket."""
    capped = change == "max_rows"
    late = sv.arrives_within("ts", timedelta(hours=2))

    @sv.transform(
        requires={"samples": [late, sv.max_rows(1000), *BOUNDS] if capped else BOUNDS},
        ensures=[sv.max_rows(1000)] if capped else [],
    )
    def hourly(samples):
        return samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
            n=samples.count(), cpu=samples.cpu.sum(), peak=samples.cpu.max()
        )

    return hourly


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("change", ["max_rows", "no arrives_within"])
@pytest.mark.parametrize(("before", "after"), [(60, 120), (60, 90), (90, 120)])
def test_an_expiry_after_a_view_stops_dropping_deletes_no_final_bucket(
    tmp_path, engine, change, before, after
):
    """#5169: hours 0 and 1 are final, and the source expired the samples
    before minute `before`: hour 0, or half of hour 1 too. The node stops
    dropping buckets, then the source expires those before `after`. That
    deleted hour 1 from the sink, or left it with the count of the rest."""
    out = str(tmp_path / "rollup")
    rows = [("a", m, 1) for m in range(0, 300, 10)]
    src = StaticSource(samples(rows), name="samples")
    first = _hourly_job(src, out)
    first.refresh(engine=engine)

    def expire(minute):
        nonlocal rows
        src.apply(Changes(deletes=samples([r for r in rows if r[1] < minute])))
        rows = [r for r in rows if r[1] >= minute]

    expire(before)
    first.refresh(engine=engine)
    held = _sink_state(out)[0]
    assert {r[1]: r[2] for r in held}[T0 + timedelta(hours=1)] == 6
    node = src.pipe(_stopped(change)).write(DeltaSink(out))
    node.refresh(engine=engine)
    assert view(node).retention is None
    src.apply(Changes(inserts=samples([("a", 300, 1)])))  # a new bucket goes on
    node.refresh(engine=engine)
    kept = _sink_state(out)
    assert len(kept[0]) == len(held) + 1
    expire(after)
    with pytest.raises(SinkKept, match="replace 1 row.s. of final buckets of bucket") as e:
        node.refresh(engine=engine)
    assert "new sink" in str(e.value) and e.value.rows is not None
    assert e.value.rows["n"].to_pylist() == [6]
    assert _sink_state(out) == kept


@pytest.mark.parametrize("change", ["max_rows", "no arrives_within"])
def test_a_restart_after_a_view_stops_dropping_keeps_the_final_buckets(tmp_path, change):
    """#5169, on a Delta source, which still serves the version the sink
    recorded: each start of the job resumes and refuses the expiry. The node
    as it was drops its final buckets, and goes on."""
    path, out = str(tmp_path / "samples"), str(tmp_path / "rollup")
    write_deltalake(path, samples([("a", m, 1) for m in range(0, 300, 10)]), configuration=CDF)

    def expire(minute):
        DeltaTable(path).delete(f"ts < '{T0 + timedelta(minutes=minute)}'")

    def start(transform):
        return DeltaSource(path, name="samples").pipe(transform).write(DeltaSink(out))

    start(rollup()).refresh()
    expire(90)
    start(rollup()).refresh()
    start(_stopped(change)).refresh()
    kept = _sink_state(out)
    assert {r[2] for r in kept[0]} == {6}
    expire(100)
    for _again in range(2):
        with pytest.raises(SinkKept, match="replace 1 row.s. of final buckets of bucket"):
            start(_stopped(change)).refresh()
        assert _sink_state(out) == kept
    start(rollup()).refresh()
    assert _sink_state(out)[0] == kept[0]


def _two_times(rows: list[tuple[int, int, int]]) -> pa.Table:
    """Rows of (id, hour of a, hour of b)."""

    def hours(i: int) -> pa.Array:
        return pa.array([T0 + timedelta(hours=r[i]) for r in rows], pa.timestamp("us"))

    ids = pa.array([r[0] for r in rows], pa.int64())
    return pa.table({"id": ids, "a": hours(1), "b": hours(2)})


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("between", [False, True], ids=["moved", "dropped between"])
def test_an_arrives_within_on_another_column_keeps_the_final_buckets(tmp_path, engine, between):
    """#5866: hour 8 of `a` is final with 2 rows, which the source expired. Dropping by `b`,
    a late row had the count 2 replaced by 1."""
    path, out = str(tmp_path / "t"), str(tmp_path / "out")
    write_deltalake(path, _two_times([(1, 8, 16), (2, 8, 16)]), configuration=CDF)

    def start(on: str | None):
        @sv.transform(requires={"t": [sv.arrives_within(on, "PT1H")] if on else []})
        def hourly(t):
            hours = {"at": t.a.truncate("h"), "seen": t.b.truncate("h")}
            return t.group_by(**hours).aggregate(n=t.count())

        node = DeltaSource(path, name="t").pipe(hourly).write(DeltaSink(out))
        return node.refresh(engine=engine)

    start("a")
    write_deltalake(path, _two_times([(3, 13, 13)]), mode="append")
    start("a")
    DeltaTable(path).delete("id < 3")
    start("a")
    if between:
        start(None)
    kept = _sink_state(out)
    assert sorted(r[2] for r in kept[0]) == [1, 2]
    write_deltalake(path, _two_times([(4, 14, 16)]), mode="append")
    for _again in range(2):
        with pytest.raises(SinkKept, match="final buckets of at, through .* by seen") as e:
            start("b")
        assert "new sink" in str(e.value)
        assert _sink_state(out) == kept
    start("a")  # back on the earlier column, the node goes on
    assert sorted(r[2] for r in _sink_state(out)[0]) == [1, 1, 2]


def test_an_arrives_within_may_move_while_no_bucket_is_final(tmp_path):
    path, out = str(tmp_path / "t"), str(tmp_path / "out")
    write_deltalake(path, _two_times([(1, 8, 8)]), configuration=CDF)
    for on in ("a", "b"):

        @sv.transform(requires={"t": [sv.arrives_within(on, "PT1H")]})
        def hourly(t):
            hours = {"at": t.a.truncate("h"), "seen": t.b.truncate("h")}
            return t.group_by(**hours).aggregate(n=t.count())

        done = DeltaSource(path, name="t").pipe(hourly).write(DeltaSink(out)).refresh()
    assert str(done.nodes[0].started).startswith("resumed")


@pytest.mark.parametrize("beside", [True, False])
@pytest.mark.parametrize("change", ["late row", "expiry", "a restart that can't resume"])
def test_no_row_is_added_to_a_final_bucket_after_a_view_stops_dropping(tmp_path, change, beside):
    """#5172: a filter leaves the full hour 0 of `a` out, so the sink has no
    row for it. What is left of the hour would pass the filter, and stand for
    it. The record names the hour as final, also if no row of it (`beside`)
    is in the sink."""
    path, out = str(tmp_path / "samples"), str(tmp_path / "rollup")
    rows = [("a", m, 1) for m in range(0, 300, 10)]
    write_deltalake(path, samples([*rows, ("c", 50, 1)] if beside else rows), configuration=CDF)
    late = sv.arrives_within("ts", timedelta(hours=2))

    def few(samples):
        hours = samples.group_by(["host", samples.ts.truncate("h").name("bucket")])
        return hours.aggregate(n=samples.count()).filter(_.n < 4)

    def start(requires):
        node = sv.transform(requires={"samples": requires})(few)
        return DeltaSource(path, name="samples").pipe(node).write(DeltaSink(out))

    start([late]).refresh()
    write_deltalake(path, samples([("a", 300, 1)]), mode="append")
    start([late]).refresh()
    node = start([])
    node.refresh()
    kept = _sink_state(out)
    want = [("a", T0 + timedelta(hours=5)), *([("c", T0)] if beside else [])]
    assert sorted(r[:2] for r in kept[0]) == want
    assert kept[1] is not None and kept[1].retention is not None
    assert kept[1].retention["final_through"] == (T0 + timedelta(hours=2)).isoformat()
    if change.startswith("a restart"):
        # The source table is created again, without what has expired.
        left = samples([r for r in [*rows, ("a", 300, 1)] if r[1] >= 40])
        shutil.rmtree(path)
        write_deltalake(path, left, configuration=CDF)
        for requires in ([late], []):
            with pytest.raises(SinkKept, match="holds final buckets of bucket, through"):
                start(requires).refresh()
            assert _sink_state(out) == kept
        return
    if change == "expiry":
        DeltaTable(path).delete(f"ts < '{T0 + timedelta(minutes=40)}'")
    else:
        write_deltalake(path, samples([("b", 5, 1)]), mode="append")
    for _again in range(2):
        with pytest.raises(SinkKept, match="would add 1 row.s. of final buckets of bucket"):
            node.refresh()
        assert _sink_state(out) == kept


@pytest.mark.parametrize("since", [0, 90])
def test_a_schema_change_after_a_view_stops_dropping_keeps_the_final_buckets(tmp_path, since):
    """#5172: a node without a contract is planned again when its source loses
    a column, and its sink is replaced. Refused where the source no longer has
    a final bucket's rows (`since` 90), each time; done where it has them."""
    path, out = str(tmp_path / "samples"), str(tmp_path / "rollup")
    rows = samples([("a", m, 1) for m in range(0, 300, 10)])
    noted = rows.append_column("note", pa.array(["x"] * rows.num_rows))
    write_deltalake(path, noted, configuration=CDF)

    def hourly(samples):
        return samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
            n=samples.count(), cpu=samples.cpu.sum(), peak=samples.cpu.max()
        )

    def start(transform):
        return DeltaSource(path, name="samples").pipe(transform).write(DeltaSink(out))

    start(rollup()).refresh()
    if since:
        DeltaTable(path).delete(f"ts < '{T0 + timedelta(minutes=since)}'")
        start(rollup()).refresh()
    node = start(hourly)
    node.refresh()
    kept = _sink_state(out)
    assert {r[2] for r in kept[0]} == {6}
    left = rows.slice(since // 10)
    write_deltalake(path, left, mode="overwrite", schema_mode="overwrite")
    if since:
        for _again in range(2):
            with pytest.raises(SinkKept, match="replace 2 row.s. of final buckets of bucket"):
                node.refresh()
            assert _sink_state(out) == kept
    else:
        write = node.refresh().nodes[-1].write
        assert write is not None and write.mode == "overwrite"
        assert _sink_state(out)[0] == kept[0]


@pytest.mark.parametrize("change", ["max_rows", "no arrives_within"])
def test_an_open_bucket_changes_after_a_view_stops_dropping(tmp_path, change):
    """Buckets after `final_through` are whole in the source: a delete there
    is applied, as in any node that keeps every bucket."""
    out = str(tmp_path / "rollup")
    rows, version = _expired_sink(out)
    src = StaticSource(rows, name="samples", version=version)
    node = src.pipe(_stopped(change)).write(DeltaSink(out))
    node.refresh()
    src.apply(Changes(deletes=samples([("a", 290, 1)])))
    node.refresh()
    counts = {r[1]: r[2] for r in _sink_state(out)[0]}
    assert counts[T0 + timedelta(hours=4)] == 5 and counts[T0] == 6


@pytest.mark.parametrize(
    ("type_", "naive"),
    [(pa.timestamp("us"), True), (pa.timestamp("us", "UTC"), False), (pa.date32(), True)],
)
def test_the_final_buckets_of_a_record_by_the_columns_type(type_, naive):
    from datetime import UTC, datetime

    days = [datetime(2026, 11, d, tzinfo=None if naive else UTC) for d in (2, 3, 4)]
    values = [d.date() for d in days] if pa.types.is_date(type_) else days
    rows = pa.table({"b": pa.array([*values, None], type_)})
    record = {"column": "b", "final_through": days[1].isoformat(), "expired": 0}
    assert held_final(rows, record)["b"].to_pylist() == values[:2]
    open_ = {"column": "b", "final_through": None}
    assert held_final(rows, {**open_, "expired": 0}).num_rows == 0
    assert held_final(rows, {**open_, "expired": None}).num_rows == 4


def test_a_meaning_change_after_an_expiry_keeps_the_final_buckets(tmp_path, monkeypatch):
    out = str(tmp_path / "rollup")
    rows, version = _expired_sink(out)
    before = _sink_state(out)
    monkeypatch.setattr(incremental, "MEANING_CHANGES", (*incremental.MEANING_CHANGES, "D999"))
    with pytest.raises(ValueError, match="expired 6 of their rows") as e:
        _hourly_job(StaticSource(rows, name="samples", version=version), out).refresh()
    assert "sverify changed what this plan computes (D999)" in str(e.value)
    assert "stay on the earlier version" in str(e.value)
    assert _sink_state(out) == before


def test_a_restart_without_a_final_bucket_computes_again(tmp_path):
    """Ruling 464 R2: with no final bucket in the sink, a restart that cannot
    resume computes the view again and says why, as before (#3750)."""
    out = str(tmp_path / "rollup")
    rows = [("a", m, 1) for m in range(0, 60, 10)]
    src = StaticSource(samples(rows), name="samples")
    node = _hourly_job(src, out)
    node.refresh()
    src.apply(Changes(inserts=samples([("a", 70, 1)])))
    node.refresh()
    again = StaticSource(samples([*rows, ("a", 70, 1), ("a", 80, 1)]), name="samples", version=5)
    entry = _hourly_job(again, out).refresh()["rollup"]
    assert entry.started is not None and "could not resume" in entry.started


def test_a_restart_behind_the_sink_keeps_the_final_buckets(tmp_path):
    """Ruling 464 R2: a source at a version below the one the sink recorded."""
    out = str(tmp_path / "rollup")
    rows = [("a", m, 1) for m in range(0, 300, 10)]
    src = StaticSource(samples(rows), name="samples")
    node = _hourly_job(src, out)
    node.refresh()
    src.apply(Changes(inserts=samples([("a", 300, 1)])))
    node.refresh()
    before = _sink_state(out)
    with pytest.raises(ValueError, match=r"samples@v1, and samples is at v0"):
        _hourly_job(StaticSource(samples(rows[6:]), name="samples"), out).refresh()
    assert _sink_state(out) == before
    # K6: with the recorded version back, the job resumes and still holds
    # the arrival boundary.
    back = _hourly_job(src, out)
    assert back.refresh()["rollup"].started.startswith("resumed from")
    src.apply(Changes(inserts=samples([("a", 5, 1)])))
    with pytest.raises(PreconditionError, match="violate arrives_within"):
        back.refresh()
    assert _sink_state(out) == before


def test_a_recreated_source_keeps_the_final_buckets(tmp_path):
    """Ruling 464 R3: the source table was dropped and created again."""
    import shutil

    uri, out = str(tmp_path / "samples"), str(tmp_path / "rollup")
    rows = [("a", m, 1) for m in range(0, 300, 10)]
    write_deltalake(uri, samples(rows), configuration=CDF)
    _hourly_job(DeltaSource(uri), out).refresh()
    before = _sink_state(out)
    shutil.rmtree(uri)
    write_deltalake(uri, samples(rows[6:]), configuration=CDF)
    with pytest.raises(ValueError, match="dropped and created again"):
        _hourly_job(DeltaSource(uri), out).refresh()
    assert _sink_state(out) == before


def test_a_record_from_before_the_field_is_refused_where_the_view_retires(tmp_path, monkeypatch):
    """Ruling 464 D3: a record of 0.11 or earlier cannot show the sink holds
    no final bucket, so a view that drops final buckets is refused."""
    from sverify import _meta
    from sverify.io import _common

    out = str(tmp_path / "rollup")
    rows = [("a", m, 1) for m in range(0, 60, 10)]
    with monkeypatch.context() as m:
        m.setattr(_common, "_retention", lambda view: None)
        m.setattr(_meta, "VERSION", "0.11.0")
        _hourly_job(StaticSource(samples(rows), name="samples"), out).refresh()
    record = DeltaSource(out).contract()
    assert record is not None and record.retention is None
    again = StaticSource(samples(rows), name="samples", version=3)
    with pytest.raises(ValueError, match="predates the field"):
        _hourly_job(again, out).refresh()


def test_a_restart_after_an_expiry_keeps_the_watermark(tmp_path):
    """Ruling 468 amendment A, item 2: the source's latest rows are deleted
    and hour 0 expires, so its largest `ts` falls back. A restart resumes the
    watermark from the record's final buckets: a row in a final hour stays
    late."""
    out = str(tmp_path / "rollup")
    rows = [("a", m, 1) for m in range(0, 300, 10)]
    src = StaticSource(samples(rows), name="samples")
    node = _hourly_job(src, out)
    node.refresh()
    gone = [r for r in rows if r[1] < 60 or r[1] >= 180]
    src.apply(Changes(deletes=samples(gone)))
    node.refresh()
    record = _sink_state(out)[1]
    assert record is not None and record.retention is not None
    assert record.retention["final_through"] == "2026-11-03T01:00:00"
    left = [r for r in rows if r not in gone]
    again = StaticSource(samples(left), name="samples", version=src.version)
    restarted = _hourly_job(again, out)
    restarted.refresh()
    before = _sink_state(out)
    again.apply(Changes(inserts=samples([("a", 90, 5)])))  # 01:30, in a final hour
    with pytest.raises(PreconditionError, match="late"):
        restarted.refresh()
    assert _sink_state(out) == before


def test_a_checked_condition_on_the_whole_state_keeps_every_bucket():
    """#4304: `max_rows` checked at run time counts the sink's rows, retired
    buckets included, so the view retires nothing and the check sees them."""

    @sv.transform(
        requires={"samples": [sv.arrives_within("ts", timedelta(hours=2)), *BOUNDS]},
        ensures=[sv.max_rows(2)],
        on_unproved="check",
    )
    def hourly(samples):
        return samples.group_by(samples.ts.truncate("h").name("bucket")).aggregate(
            n=samples.count()
        )

    src = StaticSource(samples([("a", 0, 1), ("a", 300, 1)]), name="samples")
    rec = Recorder("hourly")
    node = src.pipe(hourly).write(rec)
    (report,) = node.refresh()["hourly"].retention
    assert report.off is not None and "max_rows" in report.off
    src.apply(Changes(inserts=samples([("a", 360, 1)])))
    with pytest.raises(PostconditionError):
        node.refresh()


def test_a_sink_that_dropped_buckets_before_rows_per_kept_them(tmp_path, monkeypatch):
    """#5863: `rows_per` reads the stored rows since 0.13, so its view keeps every bucket. A
    sink whose final buckets an earlier release dropped from the state resumes, and the check
    counts them; the source's purge, or a build in place of a resume, doesn't remove them."""

    @sv.transform(
        requires={"samples": [LATE_2H, *BOUNDS]},
        ensures=[sv.rows_per("host", at_most=3)],
        on_unproved="check",
    )
    def hourly(samples):
        n = samples.count()
        return samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(n=n)

    rows, out = [("a", 0, 1), ("a", 60, 1), ("a", 300, 1)], str(tmp_path / "hourly")

    def job(rows, version=0):
        src = StaticSource(samples(rows), name="samples", version=version)
        return src, src.pipe(hourly).write(DeltaSink(out))

    with monkeypatch.context() as m:
        m.setattr(type(sv.rows_per("host", at_most=3)), "_on_state", False)
        job(rows)[1].refresh()
    before = _sink_state(out)
    assert before[1] is not None and before[1].retention is not None
    src, node = job(rows)
    assert "resumed" in str(node.refresh())
    src.apply(Changes(inserts=samples([("a", 360, 1)])))
    with pytest.raises(PostconditionError, match=r"violate rows_per\(host, at_most=3\)"):
        node.refresh()
    src, node = job(rows)
    node.refresh()
    src.apply(Changes(deletes=samples(rows[:2])))
    with pytest.raises(SinkKept, match=r"delete or replace 2 row\(s\) of final buckets"):
        node.refresh()
    with pytest.raises(SinkKept, match="holds final buckets of bucket"):
        job(rows[2:], version=1)[1].refresh()
    assert _sink_state(out) == before


# -- a resume under a changed contract (#4421, ruling 474) ---------------------


def _capped(cap, ensures):
    """Rows per host and hour, over a source of at most `cap` rows."""

    @sv.transform(requires={"samples": [LATE_2H, *BOUNDS, sv.max_rows(cap)]}, ensures=ensures)
    def hourly(samples):
        return samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
            n=samples.count()
        )

    return hourly


LATE_2H = sv.arrives_within("ts", timedelta(hours=2))


class KeepingSink(Sink):
    """A sink of its own that keeps final buckets and records its contract,
    with no CHECK constraints: it applies each change's inserts and deletes
    to the rows it holds."""

    keeps_retired = True
    writes_atomically = True

    def __init__(self, held):
        super().__init__("hourly")
        self.held = held  # {"rows": Counter, "record": json}

    def contract(self, version=None):
        record = self.held.get("record")
        return None if record is None else Contract.from_json(record)

    def source(self):
        if "rows" not in self.held:
            return None
        rows = [r for r, n in self.held["rows"].items() for _ in range(n)]
        names = self.held["names"]
        table = [dict(zip(names, r, strict=True)) for r in rows]
        return StaticSource(pa.Table.from_pylist(table, self.held["schema"]), name=self.name)

    def write(self, change):
        names = change.schema.names
        if change.replace:
            held = Counter(tuple(r.values()) for r in change.table.to_pylist())
        else:
            held = self.held["rows"]
            for r in change.change.to_pylist():
                w = r.pop(WEIGHT)
                held[tuple(r[c] for c in names)] += w
        self.held.update(rows=+held, names=names, schema=change.schema)
        self.held["record"] = change.contract.to_json()


def _sink(kind, tmp_path):
    if kind == "delta":
        return lambda: DeltaSink(str(tmp_path / "hourly"))
    held: dict = {}
    return lambda: KeepingSink(held)


@pytest.mark.parametrize("kind", ["delta", "own"])
def test_a_resume_checks_a_new_guarantee_on_the_stored_rows(kind, tmp_path):
    """#4421: the stored rows keep hour 0 (n = 2) after the source expires
    it. A job restarted under `max_rows(1)` proves `n <= 1` of the live
    source only; the record doesn't carry it, so the resume checks it on the
    stored rows and refuses, on a Delta sink (a CHECK) and a sink of its own
    (none). Nothing is written."""
    sink = _sink(kind, tmp_path)
    rows = [("a", 0, 1), ("a", 10, 1), ("a", 300, 1)]
    src = StaticSource(samples(rows), name="samples")
    node = src.pipe(_capped(3, [])).write(sink())
    node.refresh()
    src.apply(Changes(deletes=samples(rows[:2])))
    node.refresh()
    again = StaticSource(samples(rows[2:]), name="samples", version=src.version)
    with pytest.raises(PostconditionError, match=r"n <= 1.*'n': 2"):
        again.pipe(_capped(1, [_.n <= 1])).write(sink()).refresh()
    resumed = again.pipe(_capped(3, [])).write(sink())
    entry = resumed.refresh()[resumed.name]
    assert entry.started is not None and entry.started.startswith("resumed from")


@pytest.fixture(params=["delta", "own"])
def expired(request, tmp_path):
    """A sink with hours 0, 1 and 5, of which the source expired the first two, its
    rows, and a restarted job with a cap that its source's cap proves (ruling 639)."""
    sink = _sink(request.param, tmp_path)
    rows = [("a", 0, 1), ("a", 60, 1), ("a", 300, 1)]
    src = StaticSource(samples(rows), name="samples")
    node = src.pipe(_capped(3, [])).write(sink())
    node.refresh()
    src.apply(Changes(deletes=samples(rows[:2])))
    node.refresh()
    live = StaticSource(samples(rows[2:]), name="samples", version=src.version)

    def job(cap):
        return live.pipe(_capped(cap, [sv.max_rows(cap)])).write(sink())

    def stored():
        source = sink().source()
        assert source is not None
        return sorted(tuple(r.values()) for r in source.snapshot().table.to_pylist())

    return live, job, stored


def test_a_cap_added_over_expired_buckets_counts_them(expired):
    live, job, stored = expired
    before = stored()
    assert len(before) == 3
    with pytest.raises(PostconditionError, match=r"max_rows\(2\)"):
        job(2).refresh()
    assert stored() == before
    node = job(3)
    entry = node.refresh()[node.name]
    assert "max_rows(3): checked on the rows each batch changes" in str(entry.started)
    assert view(node).retention is None  # it keeps every bucket (ruling 468, U1)
    live.apply(Changes(inserts=samples([("a", 310, 1)])))
    node.refresh()
    within = stored()
    assert len(within) == 3 and within != before
    live.apply(Changes(inserts=samples([("a", 360, 1)])))  # it only opens a bucket
    for _again in range(2):
        with pytest.raises(PostconditionError, match=r"max_rows\(3\)"):
            node.refresh()
        assert stored() == within
    with pytest.raises(SinkKept):  # this source can't give the recorded version again
        job(3).refresh()
    assert stored() == within


def test_another_writers_row_leaves_a_cap_over_expired_buckets(expired, tmp_path):
    """The running job replaces the table by its own rows, which it counts. A restarted
    one can't tell which rows are its own, and stops."""
    live, job, stored = expired
    if not (tmp_path / "hourly").exists():
        pytest.skip("another writer of a Delta table")
    node = job(3)
    node.refresh()

    def append():
        table = DeltaTable(str(tmp_path / "hourly"))
        write_deltalake(table, table.to_pyarrow_table().slice(0, 1), mode="append")
        assert len(stored()) == 4

    append()
    live.apply(Changes(inserts=samples([("a", 310, 1)])))
    node.refresh()
    assert len(set(stored())) == len(stored()) == 3
    append()
    before = stored()
    with pytest.raises((PostconditionError, SinkKept)):
        job(3).refresh()
    assert stored() == before


def test_a_cap_over_expired_buckets_counts_a_released_row(tmp_path):
    key = sv.unique("host", "ts")

    def job(src, *ensures):
        @sv.transform(
            requires={"samples": [LATE_2H, *BOUNDS, sv.max_rows(3), key]},
            ensures=[*ensures],
            on_violation="quarantine",
        )
        def hourly(samples):
            return samples.group_by(samples.ts.truncate("h").name("bucket")).aggregate(
                n=samples.count()
            )

        return src.pipe(hourly).write(DeltaSink(str(tmp_path / "hourly")))

    rows = [("a", 0, 1), ("a", 60, 1), ("a", 300, 1)]
    clash = [("a", 360, 1), ("a", 360, 2)]
    src = StaticSource(samples(rows), name="samples")
    node = job(src)
    node.refresh()
    src.apply(Changes(deletes=samples(rows[:2])))
    node.refresh()
    src.apply(Changes(inserts=samples(clash)))
    node.refresh()
    live = StaticSource(samples([rows[2], *clash]), name="samples", version=src.version)

    def count():
        return DeltaTable(str(tmp_path / "hourly")).to_pyarrow_table().num_rows

    node = job(live, sv.max_rows(3))
    assert "checked on the rows" in str(node.refresh()[node.name].started)
    assert count() == 3
    live.apply(Changes(deletes=samples(clash[1:])))  # the other one opens a bucket
    for _again in range(2):
        with pytest.raises(PostconditionError, match=r"max_rows\(3\)"):
            node.refresh()
        assert count() == 3


@pytest.mark.parametrize("fresh", [True, False])
def test_a_cap_over_a_sink_that_cant_be_read_back(fresh):
    """No check sees the final buckets of such a sink, so it is refused (ruling 639, R5).
    On a fresh sink the cap is proved."""

    class Unread(KeepingSink):
        writes_atomically = False

    held: dict = {}
    rows = [("a", 0, 1), ("a", 60, 1), ("a", 300, 1)]
    src = StaticSource(samples(rows), name="samples")
    if not fresh:
        node = src.pipe(_capped(3, [])).write(Unread(held))
        node.refresh()
        src.apply(Changes(deletes=samples(rows[:2])))
        node.refresh()
    live = StaticSource(samples(rows[2:]), name="samples", version=src.version)
    node = live.pipe(_capped(3, [sv.max_rows(3)])).write(Unread(held))
    if fresh:
        node.refresh()
        live.apply(Changes(inserts=samples([("a", 360, 1)])))
        node.refresh()
        assert view(node).resting == [] and sum(held["rows"].values()) == 2
        return
    before = dict(held)
    with pytest.raises(SinkKept, match="can't be checked on them|write the node to a new sink"):
        node.refresh()
    assert held == before


def _totals(cap, extra, ensures):
    @sv.transform(
        requires={"t": [_.x <= cap, _.x >= 0, _.x.notnull(), _.g.notnull(), *extra]},
        ensures=ensures,
    )
    def totals(t):
        return t.group_by("g").aggregate(total=t.x.sum())

    return totals


def _xs(xs):
    return pa.table({"g": pa.array(["a"] * len(xs)), "x": pa.array(xs, pa.int64())})


def test_a_resume_checks_the_live_source_under_new_preconditions(tmp_path):
    """Ruling 474, N2: a live row `x = 500` stored under `x <= 1000` breaks
    the restarted job's `x <= 10`, so the resume raises before 60 rows of
    `x = 10` could take the total past the `total <= 1000` it proves.
    Guards the existing check (`Pipeline._check_new_requires` on every view
    build): the whole live source is checked under the current
    preconditions before a resume uses the stored state."""
    out = str(tmp_path / "totals")
    src = StaticSource(_xs([500]), name="t")
    src.pipe(_totals(1000, [], [])).write(DeltaSink(out)).refresh()
    again = StaticSource(_xs([500]), name="t", version=src.version)
    node = again.pipe(_totals(10, [sv.max_rows(100)], [_.total <= 1000])).write(DeltaSink(out))
    with pytest.raises(PreconditionError, match=r"x <= 10"):
        node.refresh()
    assert DeltaSource(out).snapshot().table.to_pylist() == [{"g": "a", "total": 500}]


def test_a_resume_under_a_looser_precondition_goes_on(tmp_path):
    out = str(tmp_path / "totals")
    src = StaticSource(_xs([5]), name="t")
    src.pipe(_totals(10, [], [_.total >= 0])).write(DeltaSink(out)).refresh()
    again = StaticSource(_xs([5]), name="t", version=src.version)
    node = again.pipe(_totals(1000, [], [_.total >= 0])).write(DeltaSink(out))
    entry = node.refresh()[node.name]
    assert entry.started is not None and entry.started.startswith("resumed from")


def test_a_resume_under_the_same_contract_checks_no_stored_row(tmp_path, monkeypatch):
    import sverify.incremental as inc

    out = str(tmp_path / "totals")
    src = StaticSource(_xs([5]), name="t")
    src.pipe(_totals(10, [], [_.total >= 0])).write(DeltaSink(out)).refresh()
    checked = []
    real = inc.violations
    monkeypatch.setattr(inc, "violations", lambda *a, **k: checked.append(a) or real(*a, **k))
    again = StaticSource(_xs([5]), name="t", version=src.version)
    node = again.pipe(_totals(10, [], [_.total >= 0])).write(DeltaSink(out))
    entry = node.refresh()[node.name]
    assert entry.started is not None and entry.started.startswith("resumed from")
    assert checked == []
