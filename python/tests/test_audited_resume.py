"""An audited restart compares the rows a sink stored with the view's
recomputation on the tables the pipeline holds (#4323 K13, ruling 493).

The reproduction: a `from_query` source restores by reading its table again,
and a row that arrived at or below the cursor while the job was down is in the
restored table but not in the sink. Before the comparison, `refresh(audit=True)`
resumed and the sink silently lacked the row."""

import json
import shutil
from datetime import timedelta

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify.errors import AuditError
from sverify.io import DeltaSink, DeltaSource, from_query
from test_io_custom import AtomicParquetSink, payments_source
from test_record_runtime import positive, under_duckdb, view
from test_retention import CDF, T0, _sink_state, rollup, samples

ASSUMES = "rows only arrive with a greater ts"


@sv.transform(requires={"payments": [_.amount >= 0]}, ensures=[_.amount > 10, _.amount.notnull()])
def big(payments):
    return payments.filter(payments.amount > 10)


class Feed:
    """A table that grows, read by a high-water mark on `ts`."""

    def __init__(self, *rows):
        self.table = pa.Table.from_pylist(list(rows))

    def add(self, *rows):
        self.table = pa.concat_tables([self.table, pa.Table.from_pylist(list(rows))])

    def since(self, ts):
        if ts is None:
            return self.table
        return self.table.filter(pc.call_function("greater", [self.table["ts"], ts]))


def feed():
    return Feed({"id": 1, "ts": 10, "amount": 30}, {"id": 2, "ts": 20, "amount": 5})


def job(f, out):
    return big(from_query(f.since, cursor_on="ts", name="payments")).write(DeltaSink(str(out)))


def held(out):
    """The sink's version and its ids."""
    table = DeltaTable(str(out))
    return table.version(), sorted(table.to_pyarrow_table()["id"].to_pylist())


LATE = {"id": 3, "ts": 15, "amount": 50}  # at or below the cursor, 20
NEXT = {"id": 4, "ts": 30, "amount": 60}


def test_an_audited_restart_finds_a_row_below_the_cursor(tmp_path):
    f, out = feed(), tmp_path / "big"
    job(f, out).refresh()
    before = held(out)
    f.add(LATE)
    with pytest.raises(AuditError) as e:
        job(f, out).refresh(audit=True)
    text = str(e.value)
    assert "big" in text and "stored" in text and "nothing was written" in text
    assert "source 'payments'" in text and ASSUMES in text
    assert "outside sverify" in text and "new sink" in text
    assert held(out) == before


def test_an_audited_restart_passes_a_late_row_that_the_node_filters_out(tmp_path):
    """The stored rows are right, and nothing says what the earlier process read (#5925). The
    process that read the source finds the same row."""
    f, out = feed(), tmp_path / "big"
    running = job(f, out)
    running.refresh()
    f.add({**LATE, "amount": 5})  # `big` filters it out
    with pytest.raises(AuditError, match=ASSUMES):
        running.refresh(audit=True)
    node = job(f, out)
    started = node.refresh(audit=True)["big"].started
    assert started is not None and started.endswith("audit: matches recomputation")
    f.add(NEXT)
    node.refresh(audit=True)
    assert held(out)[1] == [1, 4]


def test_an_audited_restart_with_no_late_row_resumes_and_says_it_compared(tmp_path):
    f, out = feed(), tmp_path / "big"
    job(f, out).refresh()
    entry = job(f, out).refresh(audit=True)["big"]
    assert entry.started is not None
    assert entry.started.startswith("resumed from")
    assert entry.started.endswith("audit: matches recomputation")
    assert entry.write is not None and entry.write.mode == "skipped"


def test_a_pending_batch_is_not_applied_before_the_comparison_raises(tmp_path):
    f, out = feed(), tmp_path / "big"
    job(f, out).refresh()
    before = held(out)
    f.add(LATE, NEXT)
    with pytest.raises(AuditError) as e:
        job(f, out).refresh(audit=True)
    assert ASSUMES in str(e.value) and "nothing was written" in str(e.value)
    assert held(out) == before


def test_an_unaudited_restart_then_an_audited_refresh_names_the_source(tmp_path):
    f, out = feed(), tmp_path / "big"
    job(f, out).refresh()
    f.add(LATE)
    node = job(f, out)
    assert node.refresh()["big"].write.mode == "skipped"  # unaudited: missed, as documented
    before = held(out)
    f.add(NEXT)
    with pytest.raises(AuditError) as e:
        node.refresh(audit=True)
    text = str(e.value)
    assert "source 'payments'" in text and ASSUMES in text and "nothing was written" in text
    assert held(out) == before


def test_an_unaudited_restart_resumes_as_before(tmp_path):
    f, out = feed(), tmp_path / "big"
    job(f, out).refresh()
    f.add(LATE)
    entry = job(f, out).refresh()["big"]
    assert entry.started is not None and "audit:" not in entry.started
    assert entry.write is not None and entry.write.mode == "skipped"


def test_the_comparison_runs_once_per_process(tmp_path):
    f, out = feed(), tmp_path / "big"
    job(f, out).refresh()
    node = job(f, out)
    first = node.refresh(audit=True)["big"]
    assert first.started is not None and "audit: matches" in first.started
    f.add(NEXT)
    assert node.refresh(audit=True)["big"].write.mode == "merge"


# -- retention: only the buckets the node still maintains -----------------------


def minutes(*ms, cpu=1):
    return [{"host": "a", "ts": T0 + timedelta(minutes=m), "cpu": cpu} for m in ms]


def hourly(f, out):
    return rollup()(from_query(f.since, cursor_on="ts", name="samples")).write(DeltaSink(out))


def expired(tmp_path):
    """An hourly rollup whose hours 0 and 1 are final and retired from its
    state; the source has dropped the rows of hour 0 since, so its sink holds a
    bucket the source no longer has."""
    out = str(tmp_path / "rollup")
    f = Feed(*minutes(*range(0, 300, 10)))
    hourly(f, out).refresh()
    f.table = f.table.filter(
        pc.call_function("greater_equal", [f.table["ts"], T0 + timedelta(hours=1)])
    )
    return f, out


def test_a_restart_over_expired_final_buckets_passes_the_audit(tmp_path):
    f, out = expired(tmp_path)
    before = _sink_state(out)
    assert T0 in {r[1] for r in before[0]}
    entry = hourly(f, out).refresh(audit=True)["rollup"]
    left_out = "; final buckets through 2026-11-03T01:00:00 not compared"
    assert entry.started is not None
    assert entry.started.endswith("audit: matches recomputation" + left_out)
    assert _sink_state(out) == before


def test_a_purged_source_passes_the_audit_after_the_bound_is_removed(tmp_path):
    """The record counts no row as expired, since a query says nothing of a purge (#6673)."""
    f, out = expired(tmp_path)
    before = _sink_state(out)
    source = from_query(f.since, cursor_on="ts", name="samples")
    entry = rollup(lateness=None)(source).write(DeltaSink(out)).refresh(audit=True)["rollup"]
    assert entry.started is not None and "2026-11-03T01:00:00 not compared" in entry.started
    assert _sink_state(out)[0] == before[0]


def test_a_restart_over_a_changed_open_bucket_raises(tmp_path):
    f, out = expired(tmp_path)
    before = _sink_state(out)
    f.add(*minutes(285, cpu=5))  # a row of the open hour 4, below the cursor
    with pytest.raises(AuditError) as e:
        hourly(f, out).refresh(audit=True)
    assert "source 'samples'" in str(e.value) and ASSUMES in str(e.value)
    assert _sink_state(out) == before


# -- other views ----------------------------------------------------------------


def test_a_node_that_reads_the_context_restarts_under_audit_as_before(tmp_path):
    import ibis

    @sv.transform(requires={"samples": [sv.arrives_within("ts", timedelta(hours=2))]})
    def daily(samples):
        return samples.group_by("host").aggregate(n=samples.count()).mutate(today=ibis.today())

    uri, out = str(tmp_path / "samples"), str(tmp_path / "daily")
    write_deltalake(uri, samples([("a", m, 1) for m in range(0, 60, 10)]), configuration=CDF)
    DeltaSource(uri).pipe(daily).write(DeltaSink(out)).refresh()
    entry = DeltaSource(uri).pipe(daily).write(DeltaSink(out)).refresh(audit=True)["daily"]
    assert entry.started is not None and entry.started.startswith("computed: it reads the context")


def test_a_row_removed_from_the_sink_outside_sverify_raises_without_naming_a_source(tmp_path):
    path = tmp_path / "big.parquet"
    big(payments_source()).write(AtomicParquetSink(path)).refresh()
    pq.write_table(pq.read_table(path).slice(0, 0), path)  # its record is unchanged
    with pytest.raises(AuditError) as e:
        big(payments_source()).write(AtomicParquetSink(path)).refresh(audit=True)
    text = str(e.value)
    assert "big" in text and "outside sverify" in text and "nothing was written" in text
    assert "source '" not in text and "assumption" not in text
    assert pq.read_table(path).num_rows == 0


def test_an_open_plan_on_another_engine_is_resumed_and_not_compared():
    """A stored node is refused unless its plan is determined, so the skip is
    reached by a view of a pipeline: uncontracted, with no report to say so."""

    def ranked(t):
        return t.mutate(r=t.k.rank())

    stored = under_duckdb(ranked)
    v = view("polars", ranked, resume=stored)
    assert v.fallback is not None and not v.deterministic
    assert v._compare_resumed() == "audit: not compared, the plan leaves a value open"
    assert v._compare_resumed() is None
    v.pipeline.refresh(audit=True)


def test_a_determined_plan_on_another_engine_is_compared():
    stored = under_duckdb(lambda t: positive(t), engine_version="0.0.1")
    v = view("polars", lambda t: positive(t), resume=stored)
    assert v.deterministic and v._compare_resumed() == "audit: matches recomputation"
    v.pipeline.refresh(audit=True)


def test_an_audit_error_in_the_resume_is_not_a_failure_to_resume(monkeypatch, tmp_path):
    from sverify import nodes

    f, out = feed(), tmp_path / "big"
    job(f, out).refresh()
    load = nodes._Stage._load

    def load_then_refuse(node, leaves, versions, engine, resume, *args, **kwargs):
        if resume is not None:
            raise AuditError("refused while resuming")
        return load(node, leaves, versions, engine, resume, *args, **kwargs)

    monkeypatch.setattr(nodes._Stage, "_load", staticmethod(load_then_refuse))
    with pytest.raises(AuditError, match="refused while resuming"):
        job(f, out).refresh(audit=True)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("how", ["vacuumed", "created again"])
@pytest.mark.parametrize("again", [True, False], ids=["restarted", "resumed earlier"])
def test_an_audit_goes_on_where_the_files_of_the_stored_version_are_gone(
    tmp_path, target, how, again
):
    """#6149: the audit compared the stored rows with the tables as they were, whose
    files DuckDB no longer found, and a job that audits on each restart never went on."""
    old = pa.table({"k": [1, 2], "w": [10, 20]})
    write_deltalake(tmp_path / "o", pa.table({"k": [1, 2, 3], "v": [1, 2, 3]}))
    write_deltalake(tmp_path / "c", old)

    @sv.transform()
    def both(o, c):
        return o.join(c, "k").select("k", "v", "w")

    def job():
        sources = (DeltaSource(str(tmp_path / t), name=t) for t in ("o", "c"))
        return both(*sources).write(DeltaSink(str(tmp_path / "both")))

    job().refresh(engine=target)
    node = job()
    if not again:
        node.refresh(engine=target)
    if how == "vacuumed":
        table = DeltaTable(str(tmp_path / "c"))
        files = list((tmp_path / "c").glob("*.parquet"))
        table.update({"w": "w + 1"})
        table.vacuum(retention_hours=0, dry_run=False, enforce_retention_duration=False)
        for file in files:  # a vacuum goes by the clock, and once left them there
            file.unlink(missing_ok=True)
    else:
        shutil.rmtree(tmp_path / "c")
        write_deltalake(tmp_path / "c", old)
        DeltaTable(str(tmp_path / "c")).update({"w": "w + 1"})
    entry = node.refresh(engine=target, audit=True)["both"]
    if again and how == "vacuumed":
        assert "the stored rows are not compared, the files of c@v0 are gone" in entry.started
    stored = DeltaTable(str(tmp_path / "both")).to_pyarrow_table().to_pylist()
    assert sorted((r["k"], r["v"], r["w"]) for r in stored) == [(1, 1, 11), (2, 2, 21)]
    node.refresh(engine=target, audit=True)


def _claims(path, rows, rule="amount >= 0"):
    """A Delta table of `rows` whose log states the CHECK `rule`, though no writer checked it."""
    write_deltalake(path, _amounts(rows), configuration=CDF)
    log = path / "_delta_log"
    first = [json.loads(line) for line in (log / f"{0:020}.json").read_text().splitlines()]
    meta = next(a for a in first if "metaData" in a)
    meta["metaData"]["configuration"]["delta.constraints.rule"] = rule
    done = {"commitInfo": {"timestamp": 1, "operation": "ADD CONSTRAINT"}}
    (log / f"{1:020}.json").write_text("".join(json.dumps(a) + "\n" for a in (meta, done)))


def _amounts(rows):
    return pa.table(
        {
            "id": pa.array([i for i, _a in rows], pa.int64()),
            "amount": pa.array([a for _i, a in rows], pa.int64()),
        }
    )


@sv.transform(requires={"t": [_.amount >= 0]})
def amounts(t):
    return t.select("id", "amount")


@pytest.mark.parametrize("engine", PROFILED)
def test_a_running_audit_checks_old_rows_that_the_metadata_vouched_for(tmp_path, engine):
    """#5916: only the first refresh and the inserted rows were checked, so a row that an
    earlier refresh without an audit took on a CHECK's word stayed unseen."""
    src, out = tmp_path / "t", tmp_path / "out"
    _claims(src, [(1, 5), (2, -3)])
    node = amounts(DeltaSource(str(src), name="t")).write(DeltaSink(str(out)))
    (how,) = node.refresh(engine=engine).nodes[0].preconditions
    assert how.source == "Delta constraint"
    wrong = r"1 row\(s\) of t violate \(_.amount >= 0\), which Delta constraint discharged"
    before = held(out)
    with pytest.raises(AuditError, match=wrong):
        node.refresh(engine=engine, audit=True)  # an unchanged table
    write_deltalake(src, _amounts([(3, 7)]), mode="append")
    with pytest.raises(AuditError, match=wrong):
        node.refresh(engine=engine, audit=True)  # a good row beside the bad one
    assert held(out) == before
    DeltaTable(src).delete("id = 2")
    assert node.refresh(engine=engine, audit=True).outcome == "ok"  # corrected with this batch
    assert held(out)[1] == [1, 3]
    DeltaTable(src).delete()
    assert node.refresh(engine=engine, audit=True).outcome == "ok"
    assert held(out)[1] == []


def test_a_running_audit_checks_a_table_that_did_not_change(tmp_path):
    """The bad row is in the one of two tables that the batch leaves as it is."""
    for name, rows in (("t", [(1, 5), (2, -3)]), ("u", [(1, 1)])):
        _claims(tmp_path / name, rows)

    @sv.transform(requires={"t": [_.amount >= 0], "u": [_.amount >= 0]})
    def both(t, u):
        return t.join(u, "id").select("id", total=t.amount)

    node = both(*(DeltaSource(str(tmp_path / n), name=n) for n in "tu"))
    node.refresh()
    write_deltalake(tmp_path / "u", _amounts([(9, 9)]), mode="append")
    with pytest.raises(AuditError, match=r"1 row\(s\) of t violate"):
        node.refresh(audit=True)


def test_an_audit_leaves_out_a_null_that_the_rule_allows(tmp_path):
    """SQL's CHECK passes on NULL, and the precondition says so too."""
    _claims(tmp_path / "t", [(1, None), (2, 3)])

    @sv.transform(requires={"t": [_.amount.isnull() | (_.amount >= 0)]})
    def kept(t):
        return t.select("id", "amount")

    node = kept(DeltaSource(str(tmp_path / "t"), name="t"))
    node.refresh()
    assert node.refresh(audit=True).outcome == "ok"
