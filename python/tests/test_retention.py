"""Retention by watermark (#294): `arrives_within` on a source, checked on
every batch, and a view over time buckets of it that drops the final buckets
from its state (`sverify._retention`, `analysis/Sverify/Analysis/Retention.lean`)."""

import math
import random
from collections import Counter
from datetime import datetime, timedelta

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _

import sverify as sv
from _engines import PROFILED
from _pipelines import recomputed
from sverify import incremental
from sverify._state import arrow_of
from sverify.errors import PreconditionError
from sverify.io import Changes, DeltaSink, DeltaSource, Sink, StaticSource, sink_from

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
    @sv.transform(requires={"samples": [sv.arrives_within("ts", lateness), *BOUNDS]})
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
    # Twelve hours of samples: the state reaches its bound after three, and
    # each later hour retires a bucket per host.
    for minute in range(60, 60 * 12, 10):
        src.apply(Changes(inserts=samples([("a", minute, 1), ("b", minute, 2)])))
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
    # Latest 4:30, watermark 2:30: buckets 0:00 and 1:00 are final.
    assert (report.open, report.retired, report.bound, report.rows) == (3, 2, 3, 3)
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
@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("expire", [False, True])
def test_retention_matches_a_full_recompute(seed, engine, expire):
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
    import ibis

    return ibis.interval(minutes=n)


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


# -- a source with its own retention ----------------------------------------------


def flight_job(log, sink):
    from sverify.io.flight import FlightSource

    src = FlightSource(f"grpc://127.0.0.1:{log.port}", "samples", schema=SCHEMA)
    return src.pipe(rollup()).write(sink)


def put_hour(log, hour):
    """One batch: both hosts' samples of hour `hour`, every 10 minutes."""
    fl = pytest.importorskip("pyarrow.flight")
    client = fl.connect(f"grpc://127.0.0.1:{log.port}")
    writer, acks = client.do_put(fl.FlightDescriptor.for_path("samples"), SCHEMA)
    rows = [(h, 60 * hour + m, m) for m in range(0, 60, 10) for h in "ab"]
    writer.write_batch(samples(rows).to_batches()[0])
    acks.read()
    writer.close()
    client.close()
    return rows


@pytest.mark.slow
def test_a_flight_log_that_expires_batches():
    pytest.importorskip("pyarrow.flight")
    from sverify.testing import FlightLog

    # The log keeps 4 one-hour batches; with 2 h of lateness, a batch
    # expires once its hour is final.
    log = FlightLog(keep=4)
    try:
        sink = Recorder()
        node = flight_job(log, sink)
        history = StaticSource(samples([]), name="samples")
        for hour in range(12):
            history.apply(Changes(inserts=samples(put_hour(log, hour))))
            out = node.refresh()["rollup"]
            (report,) = out.retention
            assert report.off is None and report.open <= report.bound == 3
            assert sink.sorted() == full(node, history)
        assert arrivals(out).endswith("12 expired row(s) deleted from final buckets")
    finally:
        log.shutdown()
    # A log that keeps 3 batches expires rows before the watermark of an
    # hour that is still open: at 3:00 the watermark is 0:50.
    log = FlightLog(keep=3)
    try:
        node = flight_job(log, Recorder())
        for hour in range(3):
            put_hour(log, hour)
        node.refresh()
        put_hour(log, 3)
        with pytest.raises(PreconditionError, match="not final yet"):
            node.refresh()
    finally:
        log.shutdown()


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
    import ibis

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


def _hourly_job(src, out):
    return src.pipe(rollup()).write(DeltaSink(out))


def _sink_state(out):
    rows = sorted(map(tuple, (r.values() for r in DeltaSource(out).snapshot().table.to_pylist())))
    return rows, DeltaSource(out).contract()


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
        "expired": 6,
    }
    # A crash; the source moves on and serves only its new version.
    later = [r for r in rows if r[1] >= 60] + [("a", 300, 1)]
    again = StaticSource(samples(later), name="samples", version=src.version + 1)
    with pytest.raises(ValueError, match="final buckets") as e:
        _hourly_job(again, out).refresh(engine=engine)
    assert "rollup" in str(e.value) and "bucket" in str(e.value)
    assert _sink_state(out) == before


def test_a_foreign_commit_to_the_sink_keeps_the_final_buckets(tmp_path):
    """#4595: another writer changes rows of the sink after its last record,
    so the job can't resume from it; the record still names final buckets,
    and the restart refuses to rebuild over them."""
    out = str(tmp_path / "rollup")
    rows = [("a", m, 1) for m in range(0, 300, 10)]
    src = StaticSource(samples(rows), name="samples")
    node = _hourly_job(src, out)
    node.refresh()
    src.apply(Changes(deletes=samples([r for r in rows if r[1] < 60])))
    node.refresh()
    DeltaTable(out).update({"n": "n + 1"}, predicate="bucket = '2026-11-03 04:00:00'")
    before = sorted(map(tuple, (r.values() for r in DeltaSource(out).snapshot().table.to_pylist())))
    later = [r for r in rows if r[1] >= 60] + [("a", 300, 1)]
    again = StaticSource(samples(later), name="samples", version=src.version + 1)
    with pytest.raises(ValueError, match="another writer changed its rows") as e:
        _hourly_job(again, out).refresh()
    assert "final buckets of bucket, through 2026-11-03T01:00:00" in str(e.value)
    assert _sink_state(out)[0] == before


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
    """Ruling 464 D3: a record without `retention` cannot show the sink holds
    no final bucket, so a view that drops final buckets is refused."""
    from sverify.io import _common

    out = str(tmp_path / "rollup")
    rows = [("a", m, 1) for m in range(0, 300, 10)]
    with monkeypatch.context() as m:
        m.setattr(_common, "_retention", lambda view: None)  # an older sverify
        _hourly_job(StaticSource(samples(rows), name="samples"), out).refresh()
    record = DeltaSource(out).contract()
    assert record is not None and record.retention is None
    again = StaticSource(samples(rows), name="samples", version=3)
    with pytest.raises(ValueError, match="predates the field") as e:
        _hourly_job(again, out).refresh()
    # The latest stored bucket starts at 4:00: with two hours' lateness, the
    # one at 1:00 is final whatever the watermark.
    assert "at least those starting at or before 2026-11-03 01:00:00" in str(e.value)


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
