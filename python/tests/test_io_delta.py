"""Delta Lake tables as change sources (CDF), sources of preconditions and
sinks, on local tables in temporary directories."""

import json
import random
import shutil
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pyarrow.compute as pc
import pytest
from deltalake import DeltaTable, write_deltalake
from deltalake.table import TableMerger
from ibis import _

import sverify as sv
import sverify._state
import sverify.incremental
import sverify_duckdb
from _pipelines import (
    ORDERS,
    batch,
    discharged,
    doubled,
    make_orders,
    orders_table,
    paid,
    paid_nonzero,
    recomputed,
    rows,
    spy_on,
)
from sverify._weighted import WEIGHT
from sverify.conditions import ON_DATA, label
from sverify.contracts import SCHEMA
from sverify.engine import Engine
from sverify.errors import AuditError, PreconditionError, SchemaError
from sverify.incremental import IncrementalView, Pipeline, arrow_rows
from sverify.io import Changes, DeltaSink, DeltaSource, StaticSource
from sverify.io._common import ColumnStats
from sverify.io.delta import file_stats


def source_schema(node, name):
    """The schema `node`'s stage holds source `name` in (internal: what the
    stage reads, not what the node gives)."""
    assert node._stage is not None
    return node._stage.pipe.con._arrow[name].schema


# -- Step 1: a Delta table as a change source ---------------------------------


@pytest.mark.parametrize("engine", ["polars", "duckdb"])
def test_refresh_reads_the_files_that_appends_added(tmp_path, engine: Engine):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    node = doubled(paid(src))
    node.refresh(engine=engine)
    assert node.versions == {"orders": 1}
    write_deltalake(src.uri, orders_table([(3, "cy", 1)]), mode="append")
    write_deltalake(src.uri, orders_table([(4, "ada", 6)]), mode="append")
    report = batch(node, engine=engine)
    want = [(1, "ada", 10), (2, "bob", 14), (3, "cy", 2), (4, "ada", 12)]
    assert rows(node) == recomputed(node, src) == want
    assert node.versions == {"orders": 3}
    [s] = report.sources
    assert (s.start, s.end, s.mode) == (1, 3, "snapshot_diff")
    assert (s.inserts, s.deletes) == (2, 0)
    assert "Δ = snapshot v3 − snapshot v1, by the 0 file(s) removed and the 2 added" in str(report)
    assert "view doubled: orders@v3" in str(report)


def test_refresh_without_new_version_is_a_no_op(tmp_path):
    node = doubled(paid(make_orders(tmp_path / "orders", [(1, "ada", 5)])))
    node.refresh()
    assert str(batch(node).sources[0]) == "orders@v1: no new version"


def test_a_failed_refresh_changes_nothing_and_a_retry_applies_once(tmp_path):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    node = doubled(paid(src))
    node.refresh()
    # A duplicate key: Delta does not enforce keys, the node does.
    write_deltalake(src.uri, orders_table([(1, "eve", 3)]), mode="append")
    with pytest.raises(PreconditionError, match="unique"):
        node.refresh()
    assert node.versions == {"orders": 1}
    assert rows(node) == [(1, "ada", 10)]
    DeltaTable(src.uri).delete("customer = 'eve'")
    write_deltalake(src.uri, orders_table([(2, "bob", 1)]), mode="append")
    report = batch(node)
    # Eve came and went since v1.
    assert (report.sources[0].inserts, report.sources[0].deletes) == (1, 0)
    assert rows(node) == [(1, "ada", 10), (2, "bob", 2)]
    assert batch(node).sources[0].mode == "unchanged"
    assert rows(node) == [(1, "ada", 10), (2, "bob", 2)]


def _fail_after_apply(monkeypatch):
    """DuckDB updates the states in place, then the commit fails."""
    real = sverify_duckdb.DuckDBStore.apply

    def failing(self, updates):
        real(self, updates)
        raise MemoryError("out of memory")

    monkeypatch.setattr(sverify_duckdb.DuckDBStore, "apply", failing)


def _fail_putting_the_source(monkeypatch):
    """The commit fails registering the source's new contents."""
    real = sverify.incremental.put_table

    def failing(con, name, table):
        if name == "orders":
            raise MemoryError("out of memory")
        real(con, name, table)

    monkeypatch.setattr(sverify.incremental, "put_table", failing)


def _fail_recording(monkeypatch):
    """The commit fails recording a view's change for its sinks."""

    def failing(self, delta):
        raise MemoryError("out of memory")

    monkeypatch.setattr(IncrementalView, "_record", failing)


_BOUNDED = {"orders": [_.amount >= 0, _.amount < 1_000_000_000]}


@sv.transform(requires=_BOUNDED)
def per_customer(orders):
    return orders.group_by("customer").aggregate(n=orders.count(), total=orders.amount.sum())


@sv.transform(requires=_BOUNDED)
def customers(orders):
    return orders.select("customer").distinct()


@sv.transform(requires={"paid": [_.amount >= 0, _.amount < 1_000_000_000]})
def large(paid):
    return paid.filter(paid.amount > 6)


@sv.transform(requires=_BOUNDED)
def extremes(orders):
    return orders.group_by("customer").aggregate(
        lo=orders.amount.min(), hi=orders.amount.max(), n=orders.count()
    )


def _with_big(orders, *, anti: bool):
    big = orders.filter(orders.amount > 6)
    on = orders.customer == big.customer
    return orders.anti_join(big, on) if anti else orders.semi_join(big, on)


@sv.transform(requires=_BOUNDED)
def with_big(orders):
    return _with_big(orders, anti=False)


@sv.transform(requires=_BOUNDED)
def without_big(orders):
    return _with_big(orders, anti=True)


#: The views of #515: kept in DuckDB and updated in place, from a state per
#: group (COUNT, SUM, DISTINCT, MIN, MAX: #248) or a count per key (semi and
#: anti joins), and a view over a view.
_RETRIED = {
    "filter": lambda src: paid_nonzero(src),
    "count_sum": lambda src: per_customer(src),
    "distinct": lambda src: customers(src),
    "min_max": lambda src: extremes(src),
    "semi": lambda src: with_big(src),
    "anti": lambda src: without_big(src),
    "two_stages": lambda src: large(paid_nonzero(src)),
}


@pytest.mark.parametrize("fail", [_fail_after_apply, _fail_putting_the_source, _fail_recording])
@pytest.mark.parametrize("view", list(_RETRIED))
def test_a_refresh_that_fails_in_the_commit_is_retried_once(tmp_path, monkeypatch, view, fail):
    # #515: a failure after DuckDB updated a state in place left the view
    # ahead of its source versions, and the retry applied the batch again.
    src = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    node = _RETRIED[view](src).write(DeltaSink(str(tmp_path / "out")))
    node.refresh()
    assert node._stage.view.strategy in ("delta rules", "state per group")
    write_deltalake(src.uri, orders_table([(3, "ada", 9)]), mode="append")
    DeltaTable(src.uri).delete("id = 2")
    with monkeypatch.context() as m:
        fail(m)
        with pytest.raises(MemoryError):
            node.refresh()
    # Where the way back fails as well, the state is of no version (#6089).
    assert node._stage.pipe.torn or node.versions == {"orders": 1}
    node.refresh()
    assert node.versions == {"orders": 3}
    assert rows(node) == recomputed(node, src) == delta_rows(str(tmp_path / "out"))
    # The next batch applies on the right state too.
    write_deltalake(src.uri, orders_table([(4, "cy", 3)]), mode="append")
    node.refresh()
    assert rows(node) == recomputed(node, src) == delta_rows(str(tmp_path / "out"))


def test_a_version_that_is_gone_recomputes_and_says_so(tmp_path):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    node = doubled(paid(src))
    node.refresh()
    write_deltalake(src.uri, orders_table([(2, "bob", 1)]), mode="overwrite")
    DeltaTable(src.uri).create_checkpoint()
    for version in (0, 1):
        (Path(src.uri) / f"_delta_log/{version:020}.json").unlink()
    report = batch(node)
    [s] = report.sources
    assert s.mode == "recomputed"
    assert report.recomputed == ["orders"]
    assert "v2 read as a whole, as v1→v2 can't be: " in s.detail
    assert "recomputed from scratch" in str(report)
    assert rows(node) == [(2, "bob", 2)]


def _bag(table: pa.Table) -> Counter:
    return Counter(tuple(r.values()) for r in table.to_pylist())


def _words(*words: str | None) -> pa.Table:
    return pa.table({"g": pa.array([1] * len(words)), "s": pa.array(words, pa.string())})


_FEED = {"delta.enableChangeDataFeed": "true"}


_THEN = [
    (["new", "done", "done"], "g = 1", {"new": "done"}),
    (["new", "done"], "s = 'new'", {"new": "done"}),  # a row beside the matched one
    (["a", "a", "b", "x"], "g = 1", {"a": "b", "b": "a", "x": "y"}),  # net number: 0
    (["a", "b"], "g = 1", {"a": "c"}),  # `b` is matched and stays: nothing is lost
    (["a", None, "b"], "g = 1", {"a": None}),
]


def _update(uri: str, where: str, then: dict[str, str | None]) -> None:
    cases = [f"WHEN s = '{k}' THEN " + (f"'{v}'" if v else "NULL") for k, v in then.items()]
    DeltaTable(uri).update(predicate=where, updates={"s": f"CASE {' '.join(cases)} ELSE s END"})


def _counted(uri: str) -> sv.Node:
    return sv.transform()(lambda t: t.group_by("s").aggregate(n=t.count()))(
        DeltaSource(uri, name="t")
    )


def _counts(table: pa.Table) -> dict[str | None, int]:
    return {r["s"]: r["n"] for r in table.to_pylist()}


@pytest.mark.parametrize("engine", ["polars", "duckdb"])
@pytest.mark.parametrize("restarted", [False, True])
@pytest.mark.parametrize("words, where, then", _THEN)
def test_an_update_that_the_feed_lacks_rows_of(tmp_path, words, where, then, restarted, engine):
    """delta-rs before 1.8.0 leaves them out (DL-9, #7098): a count was wrong, unnoticed."""
    uri, out = str(tmp_path / "t"), str(tmp_path / "out")
    write_deltalake(uri, _words(*words), configuration=_FEED)
    node = _counted(uri).write(DeltaSink(out))
    node.refresh(engine=engine)
    _update(uri, where, then)
    if restarted:
        node = _counted(uri).write(DeltaSink(out))
    node.refresh(engine=engine)
    want = Counter(then.get(w, w) if w else w for w in words)
    assert _counts(DeltaTable(out).to_pyarrow_table()) == want


def test_two_jobs_over_an_update_that_the_feed_lacks_rows_of(tmp_path):
    uri, out = str(tmp_path / "t"), str(tmp_path / "out")
    write_deltalake(uri, _words("new", "done", "done"), configuration=_FEED)
    one, two = (_counted(uri).write(DeltaSink(out)) for _job in range(2))
    one.refresh()
    two.refresh()
    _update(uri, "g = 1", {"new": "done"})
    two.refresh()
    write_deltalake(uri, _words("new"), mode="append")
    _update(uri, "s = 'new'", {"new": "done"})
    one.refresh()
    assert _counts(DeltaTable(out).to_pyarrow_table()) == {"done": 4}


def test_a_quarantine_over_an_update_that_the_feed_lacks_rows_of(tmp_path):
    """The lost row wasn't set aside, and a later delete of it stopped the node."""
    uri = str(tmp_path / "t")
    write_deltalake(uri, _words("new", "done", "x"), configuration=_FEED)
    keep = sv.transform(requires={"t": [sv.unique("s")]}, on_violation="quarantine")
    node = keep(lambda t: t.select("s"))(DeltaSource(uri, name="t"))
    node.refresh()
    _update(uri, "s = 'new'", {"new": "done"})
    node.refresh()
    # The row that was there first stays, and the updated one is set aside.
    assert sorted(node.to_arrow()["s"].to_pylist()) == ["done", "x"]
    assert node.quarantined("t")["s"].to_pylist() == ["done"]
    DeltaTable(uri).delete("s = 'done'")
    node.refresh()
    assert node.to_arrow()["s"].to_pylist() == ["x"]
    assert node.quarantined("t").num_rows == 0


NAN = float("nan")
_LARGE = [Decimal("12345678901234567890.12"), Decimal("12345678901234567890.13"), Decimal(1)]


def _measured(x: list[float | None], rows: list[int]) -> pa.Table:
    """Rows of a key, a double with NaN and a large decimal, of which a file may hold one."""
    y = pa.array([_LARGE[k % 2] for k in rows], pa.decimal128(30, 2))
    return pa.table({"k": pa.array(rows, pa.int64()), "x": pa.array(x, pa.float64()), "y": y})


def _merge(uri: str, rows: pa.Table, on: str = "true") -> TableMerger:
    return DeltaTable(uri).merge(rows, f"t.k = c.k and {on}", "c", "t")


_FAULTS = {
    # DL-9: the new values are computed a second time for the feed.
    "random": lambda uri, c: DeltaTable(uri).update(predicate="k < 2", updates={"y": "random()"}),
    # DL-10: before 1.8.0, a file's only other value is written in place of NaN, and in the feed.
    "kept NaN": lambda uri, c: DeltaTable(uri).delete("x > 1 and k < 2"),
    "every NaN": lambda uri, c: DeltaTable(uri).delete("x > 1"),
    "merged NaN": lambda uri, c: (
        _merge(uri, c, "t.x > 1").when_matched_update({"k": "t.k + 9"}).execute()
    ),
    "overwritten NaN": lambda uri, c: write_deltalake(
        uri, c, mode="overwrite", predicate="x > 1 and k < 2"
    ),
    "updated NaN": lambda uri, c: DeltaTable(uri).update(
        predicate="x > 1 and k < 2", updates={"k": "k + 9"}
    ),
    # DL-11: the kept rows with NaN are in the feed as deleted, with 1.8.0 too.
    "equal": lambda uri, c: DeltaTable(uri).delete("x = 1.5"),
    "overwritten equal": lambda uri, c: write_deltalake(
        uri, c[:0], mode="overwrite", predicate="x = 1.5"
    ),
}


@pytest.mark.parametrize("fault", _FAULTS)
def test_a_wrong_change_file_is_not_read(tmp_path, fault):
    """Whatever the writer did to the table, a node stores what it holds (#7098)."""
    uri, out = str(tmp_path / "t"), str(tmp_path / "out")
    table = _measured([1.5, 1.5, NAN, NAN], [0, 1, 2, 3])
    write_deltalake(uri, table, configuration=_FEED)
    node = DeltaSource(uri, name="t").pipe(lambda t: t.select("k", "x", "y")).write(DeltaSink(out))
    node.refresh()
    _FAULTS[fault](uri, table[:1])
    node.refresh()
    assert Counter(map(repr, delta_rows(out))) == Counter(map(repr, delta_rows(uri)))
    DeltaTable(uri).delete("k = 3")
    node.refresh()
    assert Counter(map(repr, delta_rows(out))) == Counter(map(repr, delta_rows(uri)))


@pytest.mark.parametrize("feed", [_FEED, None], ids=["a feed", "no feed"])
def test_only_the_files_of_one_version_are_read(tmp_path, monkeypatch, feed):
    uri = str(tmp_path / "t")
    write_deltalake(uri, _words("a", "b"), configuration=feed)
    write_deltalake(uri, _words("kept"), mode="append")
    node = _counted(uri)
    node.refresh()
    whole = []
    monkeypatch.setattr("sverify.io.delta._read", lambda dt: whole.append(dt))
    write_deltalake(uri, _words("a"), mode="append")
    _update(uri, "s = 'b'", {"b": "a"})
    write_deltalake(uri, _words("c"), mode="append")
    [source] = batch(node).sources
    assert (source.inserts, source.deletes) == (3, 1)
    assert "by the 1 file(s) removed and the 3 added" in str(source)
    DeltaTable(uri).optimize.compact()
    [source] = batch(node).sources
    assert (source.inserts, source.deletes) == (0, 0)
    assert "by the 4 file(s) removed and the 1 added" in str(source) or "5 file(s)" in str(source)
    assert whole == []
    assert _counts(node.to_arrow()) == {"a": 3, "kept": 1, "c": 1}


@pytest.mark.parametrize("later", ["append", "update"])
def test_a_column_added_since(tmp_path, later):
    """The removed files are read with the new columns, as the snapshots are."""
    uri = str(tmp_path / "t")
    write_deltalake(uri, _words("a", "b"))
    write_deltalake(uri, _words("c"), mode="append")
    source = DeltaSource(uri)
    more = _words("d").append_column("more", pa.array([1]))
    write_deltalake(uri, more, mode="append", schema_mode="merge")
    if later == "update":
        _update(uri, "s = 'a'", {"a": "e"})
    change = source.changes(1).changes
    assert change is not None
    net = _bag(pa.table(change.inserts))
    net.subtract(_bag(pa.table(change.deletes)))
    updated = {} if later == "append" else {(1, "e", None): 1, (1, "a", None): -1}
    assert {row: n for row, n in net.items() if n} == {(1, "d", 1): 1} | updated


@pytest.mark.parametrize("engine", ["polars", "duckdb"])
@pytest.mark.parametrize("where", [None, "k >= 0"])
def test_a_partition_value_is_the_same_in_a_change(tmp_path, where, engine):
    """An empty text there is NULL to the table, and was `''` in the feed (#7111)."""
    uri, out = str(tmp_path / "t"), str(tmp_path / "out")
    values = ["", None, "a", "a b", "é%20/x="]
    table = pa.table({"k": range(5), "p": pa.array(values, pa.string())})
    write_deltalake(uri, table, partition_by=["p"], configuration=_FEED)
    source = DeltaSource(uri, name="t", where=where)
    node = source.pipe(lambda t: t.group_by("p").aggregate(n=t.count())).write(DeltaSink(out))
    for n in (1, 2, 3):
        node.refresh(engine=engine)
        want = {(None, 2 * n), ("a", n), ("a b", n), ("é%20/x=", n)}
        assert {(r["p"], r["n"]) for r in DeltaTable(out).to_pyarrow_table().to_pylist()} == want
        write_deltalake(uri, table, mode="append")


@pytest.mark.parametrize("engine", ["polars", "duckdb"])
def test_a_where_keeps_the_rows_of_an_encoded_path(tmp_path, engine):
    """The log encodes `p=a b`, and `where` left such a file's rows out."""
    uri = str(tmp_path / "t")
    moments = pa.array([datetime(2026, 1, 1, 2, 3, 4, 5), None], pa.timestamp("us"))
    write_deltalake(uri, pa.table({"k": [0, 1], "p": moments}), partition_by=["p"])
    source = DeltaSource(uri, name="t", where="k >= 0")
    assert sorted(source.snapshot().table["k"].to_pylist()) == [0, 1]
    node = source.pipe(lambda t: t.select("k"))
    node.refresh(engine=engine)
    assert sorted(node.to_arrow()["k"].to_pylist()) == [0, 1]


@pytest.mark.parametrize("seed", range(4))
def test_a_batch_of_commits_is_the_difference_of_the_versions(tmp_path, seed):
    """Several commits read at once, each of random rows (ruling 694)."""
    draw = random.Random(seed)

    def rows(n: int) -> pa.Table:
        keys = [draw.randrange(4) for _ in range(n)]
        p = pa.array([draw.choice(["", None, "a", "b c"]) for _ in keys], pa.string())
        x = _measured([draw.choice([1.5, NAN, None]) for _ in keys], keys)
        return x.append_column("p", p)

    def bag(table: pa.Table) -> Counter[str]:
        return Counter(map(repr, table.select(["k", "x", "y", "p"]).to_pylist()))

    for i in range(24):
        uri = str(tmp_path / str(i))
        write_deltalake(uri, rows(4), partition_by=draw.choice([None, ["p"], ["k", "p"]]))
        source = DeltaSource(uri, where=draw.choice([None, "k > 0", "x > 1"]))
        have = bag(source.snapshot(0).table)
        for _commit in range(draw.randrange(1, 4)):
            operation = draw.choice(["append", "delete", "overwrite", "update", "compact"])
            if operation == "delete":
                DeltaTable(uri).delete(draw.choice(["k = 1", "p = 'a'", "x is null"]))
            elif operation == "update":
                DeltaTable(uri).update(predicate="k = 2", updates={"k": "1"})
            elif operation == "compact":
                DeltaTable(uri).optimize.compact()
            elif operation == "append":
                write_deltalake(uri, rows(3), mode="append")
            else:
                write_deltalake(uri, rows(3), mode="overwrite")
        if source.latest() == 0:
            continue  # no row matched, so there is no commit
        batch = source.changes(0)
        assert batch.changes is not None, batch.fallback
        have.update(bag(batch.changes.inserts))
        have.subtract(bag(batch.changes.deletes))
        assert have == bag(source.snapshot().table)


def test_vacuumed_history_recomputes(tmp_path):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    node = doubled(paid(src))
    node.refresh()
    write_deltalake(src.uri, orders_table([(3, "cy", 1)]), mode="overwrite")
    DeltaTable(src.uri).vacuum(retention_hours=0, enforce_retention_duration=False, dry_run=False)
    assert batch(node).sources[0].mode == "recomputed"
    assert rows(node) == [(3, "cy", 2)]


def test_audit_compares_with_the_snapshot(tmp_path):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    node = doubled(paid(src))
    node.refresh()
    write_deltalake(src.uri, orders_table([(2, "bob", 1)]), mode="append")
    report = batch(node, audit=True)
    assert report.audited and "audit:" in str(report)
    assert rows(node) == recomputed(node, src)


def test_audit_catches_a_wrong_feed(tmp_path, monkeypatch):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    node = doubled(paid(src))
    node.refresh()
    write_deltalake(src.uri, orders_table([(2, "bob", 1)]), mode="append")
    real = DeltaSource.changes

    def lossy(self, since, *args):
        out = real(self, since, *args)
        out.changes = Changes()
        return out

    monkeypatch.setattr(DeltaSource, "changes", lossy)
    with pytest.raises(AuditError, match="nothing was applied"):
        node.refresh(audit=True)
    assert node.versions == {"orders": 1} and rows(node) == [(1, "ada", 10)]


def test_audit_catches_a_wrong_view_before_the_commit(tmp_path, monkeypatch):
    src, stored = job1(tmp_path)
    stored.refresh()
    sink_version = DeltaTable(str(tmp_path / "big")).version()
    write_deltalake(src.uri, orders_table([(3, "cy", 1)]), mode="append")
    real = IncrementalView._delta

    def wrong(self, deltas):
        delta = real(self, deltas)
        return delta.set_column(
            delta.num_columns - 1, WEIGHT, pc.call_function("multiply", [delta.column(WEIGHT), 2])
        )

    monkeypatch.setattr(IncrementalView, "_delta", wrong)
    with pytest.raises(AuditError, match="big differs from its recomputation; nothing was applied"):
        stored.refresh(audit=True)
    # State, versions and sink are as before the refresh.
    assert stored.versions == {"orders": 1}
    assert rows(stored) == [(1, "ada", 10), (2, "bob", 14)]
    assert DeltaTable(str(tmp_path / "big")).version() == sink_version
    monkeypatch.undo()
    # Audited again: had the failed refresh applied the batch to the stage's
    # copy of orders, this one would not match the snapshot.
    report = stored.refresh(audit=True)
    assert [w.mode for w in report.writes] == ["merge"]
    assert rows(stored) == [(1, "ada", 10), (2, "bob", 14), (3, "cy", 2)]


def test_views_over_views_record_source_versions(tmp_path):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    top = doubled(paid(src)).pipe(lambda t: t.filter(t.doubled > 4))
    top.refresh()
    write_deltalake(src.uri, orders_table([(2, "bob", 9)]), mode="append")
    report = batch(top)
    assert top.versions == {"orders": 2}
    assert report.versions == {"step": {"orders": 2}}
    assert rows(top) == [(1, "ada", 10), (2, "bob", 18)]


def test_timestamps_and_nulls_round_trip(tmp_path):
    schema = pa.schema(
        [pa.field("k", pa.int64(), nullable=False), pa.field("ts", pa.timestamp("us"))]
    )
    t1 = datetime(2024, 1, 1, 0, 0, 0, 123456)
    write_deltalake(
        tmp_path / "ev",
        pa.Table.from_pylist([{"k": 1, "ts": t1}], schema=schema),
        configuration={"delta.enableChangeDataFeed": "true"},
    )
    ev = DeltaSource(str(tmp_path / "ev"))
    node = ev.pipe(lambda t: t.filter(t.k > 0))
    node.refresh()
    write_deltalake(
        tmp_path / "ev", pa.Table.from_pylist([{"k": 2, "ts": None}], schema=schema), mode="append"
    )
    node.refresh()
    assert rows(node) == recomputed(node, ev) == [(1, t1), (2, None)]


# -- Step 2: preconditions from table metadata --------------------------------


@sv.transform(
    requires={
        "orders": [
            _.id.notnull(),
            _.amount >= 0,
            _.amount <= 100,
            _.customer.notnull(),
            _.customer != "eve",
            sv.unique("id"),
        ]
    },
    ensures=[_.amount >= 0],
)
def checked(orders):
    return orders.select(orders.id, orders.amount)


def first_preconditions(node):
    """How the first refresh of `node` established each precondition."""
    return discharged(node.refresh()[node.name].preconditions)


def test_preconditions_come_from_metadata(tmp_path):
    src = make_orders(
        tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)], constraints={"pos": "amount >= 0"}
    )
    node = checked(src)
    first = node.refresh()["checked"]
    assert discharged(first.preconditions) == {
        ("orders", "_.id.notnull()"): SCHEMA,
        ("orders", "(_.amount >= 0)"): "Delta constraint",
        ("orders", "(_.amount <= 100)"): "file stats @v2",
        # NULL counts are exact, even for strings ...
        ("orders", "_.customer.notnull()"): "file stats @v2",
        # ... but string bounds are not used.
        ("orders", "(_.customer != 'eve')"): ON_DATA,
        # Neither format enforces keys.
        ("orders", "unique(id)"): ON_DATA,
    }
    assert "requires orders: (_.amount <= 100) (file stats @v2, trusted)" in str(first)
    # A batch is discharged from the statistics of the files it added.
    write_deltalake(src.uri, orders_table([(3, "cy", 50)]), mode="append")
    report = batch(node)
    found = discharged(report.preconditions)
    assert found[("orders", "(_.amount <= 100)")] == "file stats @v3 (new files)"
    assert found[("orders", "(_.amount >= 0)")] == "Delta constraint"
    assert found[("orders", "unique(id)")] == ON_DATA
    assert "requires orders: (_.amount <= 100) (file stats @v3 (new files), trusted)" in str(report)
    # Statistics that do not bound the batch leave it to the data.
    write_deltalake(src.uri, orders_table([(4, "dan", 500)]), mode="append")
    with pytest.raises(PreconditionError, match=r"inserted row\(s\) of orders violate"):
        node.refresh()
    assert node.versions == {"orders": 3}


def test_missing_statistics_are_unknown(tmp_path):
    path = tmp_path / "orders"
    write_deltalake(
        path,
        orders_table([(1, "ada", 5)]),
        configuration={"delta.dataSkippingNumIndexedCols": "0"},
    )
    found = first_preconditions(checked(DeltaSource(str(path))))
    assert found[("orders", "(_.amount <= 100)")] == ON_DATA
    assert found[("orders", "_.id.notnull()")] == SCHEMA


def test_one_file_without_statistics_makes_a_column_unknown(tmp_path):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    DeltaTable(src.uri).alter.set_table_properties({"delta.dataSkippingNumIndexedCols": "0"})
    write_deltalake(src.uri, orders_table([(2, "bob", 6)]), mode="append")
    assert first_preconditions(checked(src))[("orders", "(_.amount <= 100)")] == ON_DATA


def test_truncated_timestamp_statistics_are_widened(tmp_path):
    schema = pa.schema([pa.field("ts", pa.timestamp("us"), nullable=False)])
    t1 = datetime(2024, 1, 1, 0, 0, 0, 123456)
    write_deltalake(tmp_path / "ev", pa.Table.from_pylist([{"ts": t1}], schema=schema))
    bounds = [
        _.ts >= datetime(2024, 1, 1),
        _.ts <= datetime(2024, 1, 1, 0, 0, 0, 124000),
        _.ts <= t1,
    ]

    @sv.transform(requires={"t": bounds})
    def f(t):
        return t

    found = first_preconditions(f(DeltaSource(str(tmp_path / "ev"))))
    # Delta keeps the maximum as ...00.123000; the true maximum is up to
    # 999 µs later, so only the weaker bound follows from the statistics.
    assert [found[("ev", label(c))] for c in bounds] == [
        "file stats @v0",
        "file stats @v0",
        ON_DATA,
    ]


def test_tables_without_metadata_are_checked_on_data():
    con = sv.connect()
    con.create(
        "orders",
        ibis.schema({"id": "!int64", "customer": "string", "amount": "int64"}),
        [(1, "ada", 5)],
    )
    checked(con.table("orders"))
    assert checked.report is not None
    assert set(discharged(checked.report.preconditions).values()) == {ON_DATA}


# -- Step 3: a Delta sink that carries the contract ---------------------------


def delta_rows(uri):
    t = pa.table(DeltaTable(uri).to_pyarrow_table())
    return sorted((tuple(r.values()) for r in t.to_pylist()), key=repr)


def job1(tmp_path, src=None):
    """`doubled(paid(orders))` stored in `big`; a new job each call."""
    if src is None:
        src = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    return src, doubled(paid(src)).write(DeltaSink(str(tmp_path / "big")))


def test_sink_writes_contract_and_changes(tmp_path):
    src, stored = job1(tmp_path)
    uri = str(tmp_path / "big")
    first = stored.refresh().writes[0]
    assert first.mode == "created"
    assert delta_rows(uri) == sorted(rows(stored), key=repr)
    out = DeltaTable(uri)
    fields = {f.name: f.nullable for f in pa.schema(out.schema().to_arrow())}
    # `id` is NOT NULL in the source, so the report shows it never NULL (#691).
    assert fields == {"id": False, "customer": True, "doubled": False}
    assert out.metadata().configuration["delta.constraints.sverify_1"] == "doubled >= 0"
    assert out.transaction_version("sverify:big") == 1
    contract = DeltaSource(uri).contract()
    assert contract is not None
    assert contract.sources == {"orders": 1} and contract.unique == [["id"]]
    assert contract.plan == first.contract.plan and len(contract.plan) == 64
    # A change to the source becomes one MERGE commit on the sink.
    dt = DeltaTable(src.uri)
    dt.update(updates={"amount": "amount + 1"}, predicate="id = 1")
    write_deltalake(dt, orders_table([(3, "cy", 0)]), mode="append")
    before = DeltaTable(uri).version()
    second = stored.refresh().writes[0]
    assert second.mode == "merge" and second.version == before + 1
    assert (second.inserts, second.deletes) == (2, 1)
    assert delta_rows(uri) == rows(stored) == [(1, "ada", 12), (2, "bob", 14), (3, "cy", 0)]
    later = DeltaSource(uri).contract()
    assert later is not None and later.sources == {"orders": 3}
    assert DeltaTable(uri).transaction_version("sverify:big") == 3


def test_sink_writes_exactly_once(tmp_path):
    src, stored = job1(tmp_path)
    stored.refresh()
    version = DeltaTable(str(tmp_path / "big")).version()
    assert stored.refresh().writes[0].mode == "skipped"
    # A restarted job at the same source versions finds its commit.
    _, again = job1(tmp_path, src)
    assert again.refresh().writes[0].mode == "skipped"
    assert DeltaTable(str(tmp_path / "big")).version() == version
    # At a later version, a restarted job resumes and merges the change.
    write_deltalake(src.uri, orders_table([(3, "cy", 1)]), mode="append")
    _, later = job1(tmp_path, src)
    assert later.refresh().writes[0].mode == "merge"
    assert delta_rows(str(tmp_path / "big")) == sorted(rows(later), key=repr)


def test_sink_keeps_multiplicities_and_nulls(tmp_path):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "ada", 5), (3, None, 1)])
    names = src.pipe(lambda o: o.select(o.customer, o.amount)).write(
        DeltaSink(str(tmp_path / "names"))
    )
    names.refresh()
    DeltaTable(src.uri).delete("id = 1")
    write_deltalake(src.uri, orders_table([(4, None, 1), (5, "ada", 5)]), mode="append")
    names.refresh()
    assert delta_rows(str(tmp_path / "names")) == sorted(rows(names), key=repr)
    assert len(rows(names)) == 4


def test_contracts_travel_between_jobs(tmp_path):
    src, stored = job1(tmp_path)
    stored.refresh()

    @sv.transform(
        requires={"t": [_.doubled >= 0, _.doubled.notnull(), sv.unique("id")]},
        ensures=[_.half >= 0],
    )
    def halved(t):
        return t.select(t.id, half=t.doubled // 2)

    # Job 2 reads job 1's output; its preconditions come from job 1's contract.
    big = DeltaSource(str(tmp_path / "big"))
    halves = halved(big)
    assert first_preconditions(halves) == {
        ("big", "(_.doubled >= 0)"): "Delta constraint",
        ("big", "_.doubled.notnull()"): SCHEMA,
        ("big", "unique(id)"): ON_DATA,
    }
    # Job 1 moves on; job 2 follows the sink's own change feed.
    write_deltalake(src.uri, orders_table([(3, "cy", 4)]), mode="append")
    stored.refresh()
    report = batch(halves)
    assert report.sources[0].mode == "snapshot_diff"
    assert rows(halves) == recomputed(halves, big) == [(1, 5), (2, 7), (3, 4)]
    assert discharged(report.preconditions)[("big", "(_.doubled >= 0)")] == "Delta constraint"


# -- Schema evolution ---------------------------------------------------------


def test_added_column_is_left_out(tmp_path):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    node = doubled(paid(src))
    node.refresh()
    wide = orders_table([(3, "cy", 1)]).append_column("note", pa.array(["new"]))
    write_deltalake(src.uri, wide, mode="append", schema_mode="merge")
    [s] = batch(node).sources
    assert "schema: added note, read in the old schema" in s.detail
    assert rows(node) == [(1, "ada", 10), (2, "bob", 14), (3, "cy", 2)]
    assert source_schema(node, "orders") == ORDERS
    # The next batch is read the same way.
    write_deltalake(src.uri, wide.set_column(0, "id", pa.array([4])), mode="append")
    assert batch(node).sources[0].mode == "snapshot_diff"
    assert rows(node) == [(1, "ada", 10), (2, "bob", 14), (3, "cy", 2), (4, "cy", 2)]


NARROW = pa.schema([pa.field("id", pa.int64(), nullable=False), pa.field("amount", pa.int32())])


def narrow_orders(path, rows):
    cdf = {"delta.enableChangeDataFeed": "true"}
    write_deltalake(path, pa.Table.from_pylist(rows, schema=NARROW), configuration=cdf)
    return DeltaSource(str(path), name="orders")


def widen(path, rows):
    schema = pa.schema([NARROW.field("id"), pa.field("amount", pa.int64())])
    table = pa.Table.from_pylist(rows, schema=schema)
    write_deltalake(path, table, mode="overwrite", schema_mode="overwrite")


def pos(orders):
    return orders.filter(orders.amount > 0)


def ids(orders):
    return orders.select(orders.id)


def test_widened_column_whose_values_fit_is_read_as_before(tmp_path):
    src = narrow_orders(tmp_path / "o", [{"id": 1, "amount": 5}])
    node = src.pipe(pos)
    node.refresh()
    widen(src.uri, [{"id": 1, "amount": 5}, {"id": 2, "amount": 7}])
    [s] = batch(node).sources
    assert "widened amount int32→int64" in s.detail and s.mode != "recomputed"
    assert rows(node) == [(1, 5), (2, 7)]
    assert source_schema(node, "orders") == NARROW


def test_a_node_without_a_contract_is_planned_again_for_a_dropped_column(tmp_path):
    src = narrow_orders(tmp_path / "o", [{"id": 1, "amount": 5}])
    node = src.pipe(ids)
    node.refresh()
    only_id = pa.table({"id": pa.array([1, 2], pa.int64())})
    write_deltalake(src.uri, only_id, mode="overwrite", schema_mode="overwrite")
    [s] = batch(node).sources
    assert s.mode == "recomputed" and "dropped amount" in s.detail
    assert rows(node) == [(1,), (2,)]


def test_a_node_planned_again_overwrites_its_sink(tmp_path):
    src = narrow_orders(tmp_path / "o", [{"id": 1, "amount": 5}])
    node = src.pipe(ids).write(DeltaSink(str(tmp_path / "ids")))
    assert node.refresh().writes[0].mode == "created"
    only_id = pa.table({"id": pa.array([1, 2], pa.int64())})
    write_deltalake(src.uri, only_id, mode="overwrite", schema_mode="overwrite")
    # The plan reads another schema: its state replaces the old plan's.
    [w] = node.refresh().writes
    assert (w.mode, w.inserts) == ("overwrite", 2)
    assert delta_rows(str(tmp_path / "ids")) == [(1,), (2,)]


def test_incompatible_schema_change_under_a_contract_is_refused(tmp_path):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    node = doubled(paid(src))
    node.refresh()
    renamed = orders_table([(1, "ada", 5)]).rename_columns(["id", "who", "amount"])
    write_deltalake(src.uri, renamed, mode="overwrite", schema_mode="overwrite")
    with pytest.raises(SchemaError, match="contracts proved against the old schema"):
        node.refresh()
    assert node.versions == {"orders": 1} and rows(node) == [(1, "ada", 10), (2, "bob", 14)]


# -- Static inputs and resuming from a sink -----------------------------------

REGIONS = pa.table({"customer": ["ada", "bob", "cy"], "region": ["eu", "us", "eu"]})


def by_region(orders, regions):
    joined = orders.join(regions, orders.customer == regions.customer)
    return joined.select(orders.id, regions.region, orders.amount)


def job_with_lookup(tmp_path, src, regions):
    return src.pipe(by_region, regions=regions).write(DeltaSink(str(tmp_path / "by_region")))


def test_static_lookup_table_writes_exactly_once(tmp_path):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    regions = StaticSource(REGIONS, version=1, name="regions")
    node = job_with_lookup(tmp_path, src, regions)
    first = node.refresh().writes[0]
    assert first.mode == "created"
    assert first.contract.sources == {"orders": 1, "regions": 1}
    assert first.contract.digests == {"regions": regions.digest}
    assert node.refresh().writes[0].mode == "skipped"
    # A restarted job with the same inputs finds its commit.
    again = job_with_lookup(tmp_path, src, StaticSource(REGIONS, version=1, name="regions"))
    assert again.refresh().writes[0].mode == "skipped"
    # The source moves on: one MERGE.
    write_deltalake(src.uri, orders_table([(3, "cy", 1)]), mode="append")
    assert node.refresh().writes[0].mode == "merge"
    # A new release of the lookup table: the views reading it are recomputed.
    regions.replace(REGIONS.set_column(1, "region", pa.array(["us", "us", "us"])), version=2)
    report = node.refresh()
    [_, lookup] = report["by_region"].report.sources  # type: ignore[union-attr]
    assert (lookup.start, lookup.end, lookup.mode) == (1, 2, "recomputed")
    [written] = report.writes
    assert written.mode == "merge" and written.contract.epoch == 4
    assert (
        delta_rows(str(tmp_path / "by_region"))
        == rows(node)
        == [(1, "us", 5), (2, "us", 7), (3, "us", 1)]
    )


def test_static_table_changed_without_a_version_is_refused(tmp_path):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    job_with_lookup(tmp_path, src, StaticSource(REGIONS, version=1, name="regions")).refresh()
    other = REGIONS.set_column(1, "region", pa.array(["us", "us", "us"]))
    again = job_with_lookup(tmp_path, src, StaticSource(other, version=1, name="regions"))
    with pytest.raises(ValueError, match="give the changed static table a new version"):
        again.refresh()
    with pytest.raises(ValueError, match="version above 1"):
        StaticSource(REGIONS, name="regions", version=1).replace(other, version=1)


def fail_write(monkeypatch, *, after_commit: bool) -> None:
    """The sink's next write raises, before or after its commit lands (as
    reading the version back from a store that just went down does)."""
    write = DeltaSink.write

    def failing(self, change):
        monkeypatch.setattr(DeltaSink, "write", write)
        if after_commit:
            write(self, change)
        raise OSError("dns error: the store is down")

    monkeypatch.setattr(DeltaSink, "write", failing)


@pytest.mark.parametrize("native", [True, False], ids=["native", "merge"])
@pytest.mark.parametrize("after_commit", [True, False], ids=["after", "before"])
def test_a_failed_write_is_recovered_in_the_same_process(
    tmp_path, monkeypatch, native, after_commit
):
    # Issue #488: a write that raised after its commit landed left every later
    # refresh failing until a restart.
    if not native:
        monkeypatch.setattr("sverify.io.delta.local_path", lambda uri: None)
        # Such a table isn't on S3 either, so DuckDB must not read it itself, as it does
        # where its `httpfs` and `aws` extensions load.
        monkeypatch.setattr("sverify_duckdb.scan._loadable", lambda ext: False)
    src, stored = job1(tmp_path)
    uri = str(tmp_path / "big")
    stored.refresh(engine="duckdb")
    dt = DeltaTable(src.uri)
    write_deltalake(dt, orders_table([(3, "cy", 1)]), mode="append")
    dt.update(updates={"amount": "amount + 1"}, predicate="id = 1")
    fail_write(monkeypatch, after_commit=after_commit)
    with pytest.raises(OSError, match="store is down"):
        stored.refresh(engine="duckdb")
    epoch = DeltaTable(uri).transaction_version("sverify:big")
    assert epoch == (3 if after_commit else 1)
    # The store is back, and the source moved on again.
    dt = DeltaTable(src.uri)
    dt.delete("id = 2")
    write_deltalake(dt, orders_table([(4, "dee", 2)]), mode="append")
    [written] = stored.refresh(engine="duckdb").writes
    assert written.mode == "merge" and written.contract.epoch == 5
    assert DeltaTable(uri).transaction_version("sverify:big") == 5
    assert delta_rows(uri) == sorted(rows(stored), key=repr)
    assert rows(stored) == recomputed(doubled(paid(src)), src)
    assert stored.refresh(engine="duckdb").writes[0].mode == "skipped"


def test_restarted_job_resumes_from_its_sink(tmp_path, monkeypatch):
    src, stored = job1(tmp_path)
    stored.refresh()
    uri = str(tmp_path / "big")
    # While the job is down, the source moves on.
    write_deltalake(src.uri, orders_table([(3, "cy", 1)]), mode="append")
    state = DeltaSource(uri).stored()
    assert state is not None and state.sources == {"orders": 1}
    seen = spy_on(
        monkeypatch,
        "sverify.incremental._run",
        lambda con, plan, engine=None, **_: con._arrow["orders"].num_rows,
    )
    _, again = job1(tmp_path, src)
    report = again.refresh()
    # The view is not computed: its first run is on empty inputs, for its schema.
    assert seen[0] == 0
    entry = report["big"]
    assert entry.started == f"resumed from {state.location}"
    assert entry.report is not None and entry.report.sources[0].mode == "snapshot_diff"
    assert entry.write is not None
    assert (entry.write.mode, entry.write.inserts, entry.write.deletes) == ("merge", 1, 0)
    assert delta_rows(uri) == sorted(rows(again), key=repr)
    assert rows(again) == recomputed(doubled(paid(src)), src)


def test_a_resume_that_fails_computes_and_says_why(tmp_path, monkeypatch):
    """#3750: a failure while resuming from the sink computes the node again,
    and the report names the error."""
    from sverify import nodes

    src, stored = job1(tmp_path)
    stored.refresh()
    real = nodes._Stage._load

    def failing(node, leaves, versions, engine, resume, **kw):
        if resume is not None:
            raise FileNotFoundError("s3://key:secret@bucket/part-0.parquet?sig=x is gone\nmore")
        return real(node, leaves, versions, engine, resume, **kw)

    monkeypatch.setattr(nodes._Stage, "_load", staticmethod(failing))
    _, again = job1(tmp_path, src)
    started = again.refresh()["big"].started
    assert started is not None
    assert started.startswith("computed: could not resume from ")
    assert started.endswith(": FileNotFoundError: s3://bucket/part-0.parquet is gone")
    assert rows(again) == recomputed(doubled(paid(src)), src)


def test_resume_recomputes_another_plan(tmp_path):
    src, stored = job1(tmp_path)
    stored.refresh()
    other = doubled(src).write(DeltaSink(str(tmp_path / "big")))
    started = other.refresh()["big"].started
    assert started is not None and started.startswith("computed: the plan changed")
    # A sink commit that is not the last one is not resumed from.
    assert DeltaSource(src.uri).stored() is None


def test_another_plan_overwrites_the_sink(tmp_path):
    src, stored = job1(tmp_path)
    stored.refresh()
    other = doubled(src).write(DeltaSink(str(tmp_path / "big")))
    assert other.refresh().writes[0].mode == "overwrite"
    assert delta_rows(str(tmp_path / "big")) == sorted(rows(other), key=repr)


def as_text(orders):
    return orders.select(orders.customer, doubled=orders.amount.cast("string"))


def constraints(uri):
    config = DeltaTable(uri).metadata().configuration
    return {k: v for k, v in config.items() if k.startswith("delta.constraints.")}


def test_another_plan_with_other_columns_replaces_the_table(tmp_path):
    src, stored = job1(tmp_path)
    stored.refresh()
    uri = str(tmp_path / "big")
    assert constraints(uri) == {"delta.constraints.sverify_1": "doubled >= 0"}
    # Another plan at the same source versions: other columns, no constraint.
    other = src.pipe(as_text).write(DeltaSink(uri))
    w = other.refresh().writes[0]
    assert (w.mode, w.inserts, w.constraints) == ("overwrite", 2, {})
    assert DeltaTable(uri).schema().to_arrow().names == ["customer", "doubled"]
    assert constraints(uri) == {}
    assert delta_rows(uri) == sorted(rows(other), key=repr) == [("ada", "5"), ("bob", "7")]
    # The new plan's next state is a MERGE on its own rows.
    write_deltalake(src.uri, orders_table([(3, "cy", 1)]), mode="append")
    assert other.refresh().writes[0].mode == "merge"
    assert delta_rows(uri) == sorted(rows(other), key=repr)
    # Back to the first plan. Its constraint holds once its rows are in, so
    # the commit that adds it records the epoch, and a restarted job resumes.
    _, back = job1(tmp_path, src)
    w = back.refresh().writes[0]
    assert (w.mode, w.constraints) == ("overwrite", {"sverify_1": "doubled >= 0"})
    assert constraints(uri) == {"delta.constraints.sverify_1": "doubled >= 0"}
    _, again = job1(tmp_path, src)
    entry = again.refresh()["big"]
    assert entry.started is not None and entry.started.startswith("resumed from")
    assert entry.write is not None and entry.write.mode == "skipped"
    assert delta_rows(uri) == sorted(rows(again), key=repr)


def test_a_constraint_of_another_writer_is_kept(tmp_path):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    uri = str(tmp_path / "big")
    src.pipe(as_text).write(DeltaSink(uri)).refresh()
    DeltaTable(uri).alter.add_constraint({"named": "customer IS NOT NULL"})
    _, other = job1(tmp_path, src)
    with pytest.raises(
        ValueError,
        match=r"constraints the view does not guarantee.*add them to the view.s `ensures`",
    ):
        other.refresh()
    assert delta_rows(uri) == [("ada", "5")]


@sv.transform(
    requires={"t": [_.x.between(0, 10), _.hi >= _.lo, sv.unique("id")]},
    ensures=[_.x.between(0, 10), _.hi >= _.lo],
)
def bounded(t):
    return t.select("id", "x", "lo", "hi")


def test_constraints_as_delta_stores_them_compare_equal(tmp_path):
    """Delta reads `x BETWEEN 0 AND 10` back as `x >= 0 AND x <= 10` (#439)
    and `hi >= lo` as `lo <= hi` (#487); the next write still accepts them."""
    src = StaticSource(
        pa.table({"id": [1, 2], "x": [3, 4], "lo": [0, 1], "hi": [2, 3]}), version=1, name="t"
    )
    uri = str(tmp_path / "out")
    node = bounded(src).write(DeltaSink(uri))
    assert node.refresh().writes[0].mode == "created"
    assert sorted(constraints(uri).values()) == ["lo <= hi", "x >= 0 AND x <= 10"]
    src.replace(pa.table({"id": [1, 2], "x": [3, 5], "lo": [0, 1], "hi": [2, 4]}), version=2)
    assert node.refresh().writes[0].mode == "merge"
    assert delta_rows(uri) == [(1, 3, 0, 2), (2, 5, 1, 4)]


# -- Statistics: nullable columns, doubles, deletion vectors -------------------


@sv.transform(
    requires={"orders": [(_.amount >= 0) | _.amount.isnull()]},
    ensures=[(_.amount >= 0) | _.amount.isnull()],
)
def kept(orders):
    return orders.select(orders.id, orders.amount)


def test_nullable_columns_get_bounds_from_statistics(tmp_path):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", None), (3, "cy", 7)])
    facts = [f.condition for f in src.snapshot().facts]
    assert '"amount" IS NULL OR ("amount" >= 5 AND "amount" <= 7)' in facts
    node = kept(src)
    assert first_preconditions(node) == {
        ("orders", "((_.amount >= 0) | _.amount.isnull())"): "file stats @v1"
    }
    # A file whose amounts are all NULL adds NULL and no bound.
    write_deltalake(src.uri, orders_table([(4, "dan", None), (5, "eve", None)]), mode="append")
    report = batch(node)
    assert discharged(report.preconditions) == {
        ("orders", "((_.amount >= 0) | _.amount.isnull())"): "file stats @v2 (new files)"
    }
    assert [f.condition for f in src.changes(1).facts if "amount" in f.condition] == [
        '"amount" IS NULL'
    ]
    assert rows(node) == recomputed(node, src)


def test_double_statistics_give_a_minimum_only(tmp_path):
    schema = pa.schema(
        [pa.field("id", pa.int64(), nullable=False), pa.field("price", pa.float64())]
    )
    rows = [{"id": 1, "price": 0.5}, {"id": 2, "price": float("nan")}, {"id": 3, "price": 2.5}]
    write_deltalake(tmp_path / "t", pa.Table.from_pylist(rows, schema=schema))
    # As deltalake wrote them up to 1.7.0: from 1.8.0 it gives a column with a NaN no bounds.
    log = tmp_path / "t" / "_delta_log" / f"{0:020}.json"
    actions = [json.loads(line) for line in log.read_text().splitlines()]
    [add] = [a["add"] for a in actions if "add" in a]
    stats = json.loads(add["stats"])
    stats["minValues"]["price"], stats["maxValues"]["price"] = 0.5, 2.5
    add["stats"] = json.dumps(stats)
    log.write_text("\n".join(map(json.dumps, actions)) + "\n")
    facts = [f.condition for f in DeltaSource(str(tmp_path / "t")).snapshot().facts]
    # NaN is above every double and Delta does not count NaNs: no maximum.
    assert '"price" IS NOT NULL AND "price" >= 0.5' in facts

    @sv.transform(requires={"t": [_.price >= 0.0]}, ensures=[])
    def priced(t):
        return t.select(t.id)

    found = first_preconditions(priced(DeltaSource(str(tmp_path / "t"))))
    assert found == {("t", "(_.price >= 0.0)"): "file stats @v0"}

    # A maximum of 2.5 would have "proved" this, but the NaN row violates it.
    @sv.transform(requires={"t": [_.price <= 100.0]}, ensures=[])
    def capped(t):
        return t.select(t.id)

    with pytest.raises(PreconditionError, match="1 row"):
        capped(DeltaSource(str(tmp_path / "t"))).refresh()


FIXTURE_DV = Path(__file__).parent / "data" / "delta_deletion_vectors"
"""Written by Spark 4.0.1 with Delta 4.0.0 (delta-rs cannot write deletion
vectors): a table with CDF and deletion vectors, `(1, ada, 5), (2, bob, NULL),
(3, cy, 1), (4, dan, 100)` inserted at v1 and ids 2 and 4 deleted at v2, which
adds a deletion vector to the one data file."""


def test_deletion_vectors(tmp_path, monkeypatch):
    shutil.copytree(FIXTURE_DV, tmp_path / "dv")
    src = DeltaSource(str(tmp_path / "dv"), name="orders")
    dt = src.table()
    [dv] = pa.table(dt.deletion_vectors()).to_pylist()
    assert dv["selection_vector"] == [True, False, True, False]
    # The statistics are those of all four physical rows (Delta writes
    # tightBounds: false): a NULL and 100 that are deleted. They still bound
    # the two live rows; the row count is left out.
    [stats] = file_stats(dt).values()
    assert stats["amount"] == ColumnStats(1, 100, 1, None)
    snap = src.snapshot()
    assert sorted(arrow_rows(snap.table)) == [(1, "ada", 5), (3, "cy", 1)]
    assert '"amount" IS NULL OR ("amount" >= 1 AND "amount" <= 100)' in [
        f.condition for f in snap.facts
    ]
    # A job that last ran at v1 reads the snapshot: the feed of a commit with deletion
    # vectors isn't read (ruling 694).
    node = kept(src)
    monkeypatch.setattr(src, "latest", lambda: 1)
    node.refresh()
    assert rows(node) == [(1, 5), (2, None), (3, 1), (4, 100)]
    monkeypatch.undo()
    [s] = batch(node, audit=True).sources
    assert (s.mode, s.inserts, s.deletes) == ("recomputed", 0, 2)
    assert rows(node) == [(1, 5), (3, 1)]


def test_deletion_vectors_on_some_files(tmp_path):
    """A second file, and then Spark's DELETE on the first: the usual state of
    such a table, whose flattened listing deltalake 1.7.0 refuses (DL-7, #5528)."""
    path = tmp_path / "dv"
    shutil.copytree(FIXTURE_DV, path)
    src = DeltaSource(str(path), name="orders")
    more = pa.table({"id": [5, 6], "customer": ["eve", None], "amount": [7, 8]})
    write_deltalake(path, more.cast(src.schema()), mode="append")
    # The commits are independent: swap the DELETE (v2) and the append (v3).
    delete, append = (path / "_delta_log" / f"{v:020d}.json" for v in (2, 3))
    texts = delete.read_text(), append.read_text()
    append.write_text(texts[0])
    delete.write_text(texts[1])
    want = [(1, "ada", 5), (3, "cy", 1), (5, "eve", 7), (6, None, 8)]
    assert sorted(arrow_rows(src.snapshot().table), key=lambda r: r[0]) == want
    first, second = sorted(file_stats(src.table()).values(), key=lambda f: str(f["amount"].hi))
    assert first["amount"] == ColumnStats(1, 100, 1, None)
    assert second["amount"] == ColumnStats(7, 8, 0, None)
    node = kept(src)
    node.refresh()
    assert rows(node) == [(1, 5), (3, 1), (5, 7), (6, 8)]


def test_a_deletion_vector_goes_to_its_own_file_only():
    """Files are matched by their whole path: the vector of `a/x.parquet`
    deletes nothing from the root's `x.parquet` (#4354, T2)."""
    from types import SimpleNamespace

    from sverify.io.delta import _deleted

    dvs = {"filepath": ["file:///data/t/a/x.parquet"], "selection_vector": [[True, False]]}
    dt: Any = SimpleNamespace(
        table_uri="file:///data/t/",
        protocol=lambda: SimpleNamespace(reader_features=["deletionVectors"]),
        deletion_vectors=lambda: pa.table(dvs),
    )
    got = _deleted(dt, {"x.parquet": "/l/x.parquet", "a/x.parquet": "/l/a/x.parquet"})
    assert got is not None and got.to_pylist() == [{"file": "/l/a/x.parquet", "pos": 1}]
    # A vector whose path spells the root another way is refused, not skipped:
    # its deleted rows would come back.
    dvs["filepath"] = ["file:///private/data/t/a/x.parquet"]
    with pytest.raises(ValueError, match="outside the table's root"):
        _deleted(dt, {"a/x.parquet": "/l/a/x.parquet"})


# -- Pruning files with a proved criterion -------------------------------------


def test_where_skips_files_the_reader_would_scan(tmp_path):
    path = tmp_path / "orders"
    make_orders(path, [(1, "ada", 5), (2, "bob", 50)])
    write_deltalake(path, orders_table([(3, "cy", 60), (4, "dan", 80)]), mode="append")
    src = DeltaSource(str(path), where="amount * 2 > 100")
    snap = src.snapshot()
    # Lean proves amount * 2 > 100 is not TRUE in the file with amounts in [5, 50].
    assert len(src.skipped) == 1
    assert sorted(arrow_rows(snap.table)) == [(3, "cy", 60), (4, "dan", 80)]
    assert ("amount * 2 > 100", "source filter") in [(f.condition, f.source) for f in snap.facts]
    # pyarrow's statistics pushdown keeps both files for this filter.
    dataset = DeltaTable(str(path)).to_pyarrow_dataset()
    expr = pc.field("amount") * 2 > 100
    assert len([f for f in dataset.get_fragments() if f.subset(filter=expr).row_groups]) == 2
    # As a node's source, changes are filtered the same way.
    node = src.pipe(lambda o: o.select(o.id, o.amount))
    node.refresh()
    write_deltalake(path, orders_table([(5, "eve", 10), (6, "fay", 70)]), mode="append")
    DeltaTable(str(path)).delete("id = 3")
    node.refresh(audit=True)
    assert rows(node) == [(4, 80), (6, 70)]


def test_a_where_is_recorded_without_the_views_implied_predicate(tmp_path):
    """#3752: the id a sink records names the caller's `where`, not the
    predicate a view implies on the table (#81), which its plan fixes."""
    path = tmp_path / "orders"
    make_orders(path, [(1, "ada", 5)])
    src = DeltaSource(str(path), where="amount < 10")
    raw = src._table_id()
    assert raw is not None and raw.endswith(" where amount < 10")
    assert src._restricted("amount > 1")._table_id() == raw


def test_a_restart_with_another_where_reads_its_own_rows(tmp_path):
    """#3752: a source's `where` is part of what the sink records of it, so a
    restart with another `where` neither resumes nor skips the old rows."""
    path = tmp_path / "orders"
    make_orders(path, [(1, "ada", 5), (2, "bob", 50)])
    out = str(tmp_path / "out")

    def job(where):
        return (
            DeltaSource(str(path), where=where)
            .pipe(lambda o: o.select(o.id, o.amount))
            .write(DeltaSink(out))
        )

    job("amount < 10").refresh()
    assert delta_rows(out) == [(1, 5)]
    node = job("amount > 10")
    report = node.refresh()
    assert report.writes[0].mode != "skipped"
    assert report.writes[0].cause == (
        "the table holds rows computed from another table of a source's name"
    )
    assert rows(node) == delta_rows(out) == [(2, 50)]


def test_a_sink_of_a_view_reading_the_context_is_written_each_run(tmp_path):
    """#3752, D80: a view that reads the context recomputes on every run, and
    its sink takes the recomputed rows, not a skip."""
    src = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    out = str(tmp_path / "out")
    node = src.pipe(lambda o: o.select(o.id).mutate(ts=ibis.now())).write(DeltaSink(out))
    node.refresh()
    first = node.to_arrow().column("ts").to_pylist()
    w = node.refresh().writes[0]
    assert w.cause == "the view reads the context, which it recomputes on every run"
    assert node.to_arrow().column("ts").to_pylist() != first
    stored = DeltaTable(out).to_pyarrow_table().column("ts").to_pylist()
    assert stored == node.to_arrow().column("ts").to_pylist()


# -- Pipeline internals that nodes cannot reach --------------------------------
# A node's stage is a `Pipeline` of one view whose sources it pins itself, so
# these drive `Pipeline` directly: its guard against applying changes to a
# source, a sink attached to a view without sources, resuming at another
# version than the sink stored, and replanning several views at once.


def attached(sink, view):
    """A sink writing `view` (what `node.write(sink)` sets up)."""
    sink._attach(view)
    return sink


def test_source_tables_change_only_through_refresh(tmp_path):
    src = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    pipe = Pipeline(sv.connect())
    pipe.view("big", doubled(paid(pipe.source("orders", src))))
    with pytest.raises(ValueError, match="refresh"):
        pipe.apply({"orders": Changes(inserts=[(2, "bob", 1)])})


def test_sink_needs_source_versions(tmp_path):
    con = sv.connect()
    con.create("orders", ibis.schema({"id": "int64"}), [(1,)])
    view = IncrementalView(con, con.table("orders"), "v")
    with pytest.raises(ValueError, match="without a source"):
        attached(DeltaSink(str(tmp_path / "v")), view)._commit()


def test_widened_column_that_does_not_fit_replans_the_views(tmp_path):
    src = narrow_orders(tmp_path / "o", [{"id": 1, "amount": 5}])
    pipe = Pipeline(sv.connect())
    orders = pipe.source("orders", src)
    pos = pipe.view("pos", orders.filter(orders.amount > 0))
    top = pipe.view("top", pos.table.select(pos.table.amount))
    widen(src.uri, [{"id": 1, "amount": 5}, {"id": 2, "amount": 2**40}])
    [s] = pipe.refresh().sources
    assert s.mode == "recomputed"
    assert "widened amount int32→int64" in s.detail
    assert "views planned again and recomputed: pos, top" in s.detail
    assert pos.rows() == pos.recompute() == [(1, 5), (2, 2**40)]
    assert sorted(top.rows()) == [(5,), (2**40,)]
    assert pos.schema.field("amount").type == pa.int64()
    assert pipe.versions == {"orders": 1}
    # Incremental again from the new schema.
    write_deltalake(src.uri, pa.table({"id": [3], "amount": [-1]}).cast(pos.schema), mode="append")
    assert pipe.refresh().sources[0].mode == "snapshot_diff"
    assert top.rows() == top.recompute()


def test_dropped_column_read_by_a_view_changes_nothing(tmp_path):
    src = narrow_orders(tmp_path / "o", [{"id": 1, "amount": 5}])
    pipe = Pipeline(sv.connect())
    orders = pipe.source("orders", src)
    ids = pipe.view("ids", orders.select(orders.id))
    pos = pipe.view("pos", orders.filter(orders.amount > 0))
    only_id = pa.table({"id": pa.array([1, 2], pa.int64())})
    write_deltalake(src.uri, only_id, mode="overwrite", schema_mode="overwrite")
    with pytest.raises(Exception, match="amount"):
        pipe.refresh()
    assert pipe.versions == {"orders": 0}
    assert ids.rows() == [(1,)] and pos.rows() == [(1, 5)]
    assert pipe.con._arrow["orders"].schema == NARROW


def test_dropped_column_no_view_reads_replans(tmp_path):
    src = narrow_orders(tmp_path / "o", [{"id": 1, "amount": 5}])
    pipe = Pipeline(sv.connect())
    orders = pipe.source("orders", src)
    ids = pipe.view("ids", orders.select(orders.id))
    only_id = pa.table({"id": pa.array([1, 2], pa.int64())})
    write_deltalake(src.uri, only_id, mode="overwrite", schema_mode="overwrite")
    [s] = pipe.refresh().sources
    assert s.mode == "recomputed" and "dropped amount" in s.detail
    assert ids.rows() == [(1,), (2,)]


def test_resume_at_another_version_recomputes(tmp_path):
    src, stored = job1(tmp_path)
    stored.refresh()
    state = DeltaSource(str(tmp_path / "big")).stored()
    assert state is not None
    # The source at another version than the stored state.
    write_deltalake(src.uri, orders_table([(3, "cy", 1)]), mode="append")
    pipe = Pipeline(sv.connect())
    late = pipe.view("big", doubled(paid(pipe.source("orders", src))), resume=state)
    assert late.resumed is not None
    assert "stored from orders@v1, the pipeline holds orders@v2" in late.resumed
    assert late.rows() == late.recompute() and len(late.rows()) == 3


def test_a_declared_schema_is_not_read_from_the_table_but_checked_against_it(tmp_path):
    """`schema=` answers `schema()` without opening the table, and a refresh
    raises `SchemaError` where the table is not the declared one (#1485, 18)."""
    declared = pa.schema([("id", pa.int64()), ("amount", pa.int64())])
    missing = DeltaSource(str(tmp_path / "nowhere"), schema=declared)
    assert missing.schema() == declared  # no table there: nothing was opened
    uri = str(tmp_path / "orders")
    write_deltalake(uri, pa.table({"id": [1], "amount": [5]}))
    ok = DeltaSource(uri, schema=declared)
    assert ok.snapshot().table.num_rows == 1
    wrong = DeltaSource(uri, schema=pa.schema([("id", pa.int64()), ("amount", pa.string())]))
    with pytest.raises(SchemaError, match="amount: declared string, table int64"):
        wrong.snapshot()


def test_a_column_declared_not_null_must_be_not_null_in_the_table(tmp_path):
    """The proof may take "never NULL" from `schema=`; a table that allows NULLs
    does not promise it (declared nullable over a NOT NULL column is fine)."""
    uri = str(tmp_path / "orders")
    write_deltalake(uri, pa.table({"id": [1, None]}))  # a nullable column
    strict = pa.schema([pa.field("id", pa.int64(), nullable=False)])
    with pytest.raises(SchemaError, match="id: declared NOT NULL, table nullable"):
        DeltaSource(uri, schema=strict).snapshot()
    loose = pa.schema([pa.field("id", pa.int64())])
    assert DeltaSource(uri, schema=loose).snapshot().table.num_rows == 2
    required = str(tmp_path / "required")
    write_deltalake(required, pa.table({"id": pa.array([1], pa.int64())}, schema=strict))
    assert DeltaSource(required, schema=loose).snapshot().table.num_rows == 1
    assert DeltaSource(required, schema=strict).snapshot().table.num_rows == 1


def test_a_merges_counts_take_names_the_rows_do_not_have():
    """The Arrow merge's counts of copies before and after a change sit beside
    the view's columns: a user column named as they are keeps its values, and
    the counts take other names (#4322)."""
    from sverify.io.delta import _multiplicities

    class Held:
        def weights_in(self, state, change):
            return pa.array([2], pa.int64())

    change = pa.table({"__sverify_old": [7], "__sverify_new": [8], "__weight": [1]})
    out, old, new = _multiplicities(change, None, store=Held())  # type: ignore[arg-type]
    assert len(set(out.column_names)) == out.num_columns
    assert out.column(old).to_pylist() == [1]
    assert out.column(new).to_pylist() == [2]
    assert out.select(["__sverify_old", "__sverify_new"]).to_pylist() == [
        {"__sverify_old": 7, "__sverify_new": 8}
    ]
