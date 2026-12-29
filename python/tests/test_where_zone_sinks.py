"""Sinks that a host outside UTC wrote under a source's `where` on a zoned column
(#5677, ruling 581 Z5): a node whose source has a `where` of its own is computed again once,
never resumed from rows that may be wrong. The old run is
simulated: the host's zone for `filter_rows`, and the digests of the release before the fix
(`MEANING_CHANGES` and `KNOWABLE` without the entry)."""

from __future__ import annotations

import datetime as d
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import incremental
from sverify.io import DeltaSink, DeltaSource, Source

pytest.importorskip("deltalake")
import deltalake  # noqa: E402

U = d.UTC
SCHEMA = pa.schema([("id", pa.int64()), ("ts", pa.timestamp("us", "UTC"))])
WHERE = "ts >= '2026-01-01'"
BEFORE = incremental.MEANING_CHANGES[: incremental.MEANING_CHANGES.index("#5677")]


def _t(*a: int) -> d.datetime:
    return d.datetime(*a, tzinfo=U)


def _rows(rows: list[tuple[int, d.datetime]]) -> pa.Table:
    return pa.table(
        {"id": [r[0] for r in rows], "ts": [r[1] for r in rows]},
        schema=SCHEMA,
    )


def _ids(path: str) -> list[int]:
    return sorted(deltalake.DeltaTable(path).to_pyarrow_table()["id"].to_pylist())


@pytest.fixture
def source(tmp_path: Path) -> str:
    p = str(tmp_path / "src")
    deltalake.write_deltalake(
        p,
        _rows(
            [
                (1, _t(2025, 12, 31, 12)),
                (2, _t(2026, 1, 1, 0, 30)),
                (3, _t(2026, 1, 2)),
                (5, _t(2025, 12, 31, 23, 30)),
            ]
        ),
        configuration={"delta.enableChangeDataFeed": "true"},
    )
    return p


def _node(src: str, out: str, where: str | None = WHERE, *, select: Any = ("id",)) -> Any:
    @sv.transform(ensures=[_.id > 0], requires={"t": [_.id > 0]})
    def keep(t: Any) -> Any:
        return t.select(*select)

    return DeltaSource(src, name="t", where=where).pipe(keep).write(DeltaSink(out))


def _refresh(node: Any) -> str:
    return str(node.refresh().nodes[0].started)


def _host_in_new_york(patch: pytest.MonkeyPatch) -> None:
    """The release before the fix: the change feed's rows were filtered in the host's zone, and a
    sink's digest held no entry of #5677."""
    import duckdb

    def old(table: pa.Table, where: str) -> pa.Table:
        con = duckdb.connect()
        con.execute("SET TimeZone = 'America/New_York'")
        con.register("t", table)
        return con.sql(f"SELECT * FROM t WHERE {where}").fetch_arrow_table().cast(table.schema)

    patch.setattr("sverify.io.delta.filter_rows", old)
    patch.setattr(incremental, "MEANING_CHANGES", BEFORE)
    knew = incremental.KNOWABLE[: incremental.KNOWABLE.index("#5677")]  # nothing of a `where`
    patch.setattr(incremental, "KNOWABLE", knew)
    incremental._changes_of.cache_clear()


def _append(source: str) -> None:
    """Rows with the same timestamps as the first ones: 00:45 UTC on 1 January (kept in UTC,
    dropped in New York) and 23:45 UTC on 31 December (dropped in both)."""
    deltalake.write_deltalake(
        source, _rows([(4, _t(2026, 1, 1, 0, 45)), (6, _t(2025, 12, 31, 23, 45))]), mode="append"
    )


def test_a_node_over_a_where_is_computed_again_once(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The transformation never selects `ts`: the plan still reads it, and the `where` is on it.
    The first refresh reads the table natively, in UTC; the change feed that the next one reads
    filtered in the host's zone and dropped row 4."""
    out = str(tmp_path / "out")
    with monkeypatch.context() as old:
        _host_in_new_york(old)
        _refresh(_node(source, out))
        _append(source)
        _refresh(_node(source, out))
        assert _ids(out) == [2, 3]  # row 4 is missing
    started = _refresh(_node(source, out))
    assert "#5677" in started, started
    assert _ids(out) == [2, 3, 4]
    assert _refresh(_node(source, out)).startswith("resumed")


def _version(path: str) -> int:
    return deltalake.DeltaTable(path).version()


def test_a_node_without_a_where_resumes_and_writes_nothing(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sink is not written again: the same version, and the report's write is skipped."""
    out = str(tmp_path / "out")
    with monkeypatch.context() as old:
        _host_in_new_york(old)
        _refresh(_node(source, out, where=None))
    incremental._changes_of.cache_clear()
    before = _version(out)
    report = _node(source, out, where=None).refresh()
    assert str(report.nodes[0].started).startswith("resumed"), report.nodes[0].started
    assert [w.mode for w in report.writes] in ([], ["skipped"])
    assert _version(out) == before


def test_a_where_with_a_cast_of_a_column_without_a_zone_is_found(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cast to a timestamp with a zone reads the session's zone whatever the column is, and
    no zoned type shows in the plan: any `where` of a source counts."""
    out = str(tmp_path / "out")
    where = "CAST(id AS VARCHAR) < CAST(CAST('2026-01-01' AS TIMESTAMPTZ) AS VARCHAR)"
    with monkeypatch.context() as old:
        _host_in_new_york(old)
        _refresh(_node(source, out, where=where))
    assert "#5677" in _refresh(_node(source, out, where=where))


def _hourly(src: str, out: str) -> Any:
    @sv.transform(
        requires={
            "t": [
                sv.arrives_within("ts", d.timedelta(hours=3)),
                _.id > 0,
                _.ts >= d.datetime(2000, 1, 1, tzinfo=U),
                _.ts < d.datetime(2100, 1, 1, tzinfo=U),
            ]
        }
    )
    def per_hour(t: Any) -> Any:
        # Naive buckets: on a zoned column the node keeps every bucket and drops none as final.
        return t.group_by(h=t.ts.cast("timestamp").truncate("h")).agg(n=t.count())

    return (
        DeltaSource(src, name="t", where="ts >= '2000-01-01'").pipe(per_hour).write(DeltaSink(out))
    )


def _retention(out: str) -> dict[str, Any]:
    record = DeltaSource(out).contract()
    assert record is not None and record.retention is not None
    return record.retention


def _old_hourly_sink(src: str, out: str, old: pytest.MonkeyPatch) -> None:
    """A sink with final buckets as the earlier release wrote it: hours 0, 1, 5, 9, 10, 11."""

    def hours(*hs: int) -> pa.Table:
        return _rows([(i + 1, _t(2026, 1, 1, h, 5)) for i, h in enumerate(hs)])

    deltalake.write_deltalake(
        src, hours(0, 1, 5, 9, 10), configuration={"delta.enableChangeDataFeed": "true"}
    )
    _host_in_new_york(old)
    _refresh(_hourly(src, out))
    deltalake.write_deltalake(src, hours(11), mode="append")
    _refresh(_hourly(src, out))
    # The node has final buckets: without them a delete is an ordinary change.
    assert _retention(out)["final_through"] is not None


def test_a_node_with_final_buckets_keeps_them_when_the_job_has_not_seen_the_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The source deleted hours 0 and 1 while the job was away. It computes the node again at
    the version the sink recorded, where they still exist, and takes the delete as an expiry."""
    src, out = str(tmp_path / "s"), str(tmp_path / "o")
    with monkeypatch.context() as old:
        _old_hourly_sink(src, out, old)
    held = deltalake.DeltaTable(out).to_pyarrow_table()
    deltalake.DeltaTable(src).delete("ts < '2026-01-01T03:00:00Z'")
    assert "#5677" in _refresh(_hourly(src, out))
    kept = deltalake.DeltaTable(out).to_pyarrow_table()
    assert sorted(kept["h"].to_pylist()) == sorted(held["h"].to_pylist())


def test_a_node_with_final_buckets_whose_rows_the_source_expired_stops_and_keeps_its_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The riskiest case (ruling 581 A1): a refresh saw the source delete the rows of final
    buckets, and the node must be computed again. That would write the sink without them, so it
    raises `SinkKept` and writes nothing."""
    from sverify.nodes import SinkKept

    src, out = str(tmp_path / "s"), str(tmp_path / "o")
    with monkeypatch.context() as old:
        _old_hourly_sink(src, out, old)
        deltalake.DeltaTable(src).delete("ts < '2026-01-01T03:00:00Z'")
        _refresh(_hourly(src, out))
    assert _retention(out)["expired"] > 0
    held, before = deltalake.DeltaTable(out).to_pyarrow_table(), _version(out)
    with pytest.raises(SinkKept):
        _hourly(src, out).refresh()
    assert _version(out) == before
    assert deltalake.DeltaTable(out).to_pyarrow_table().equals(held)


class _Events(Source):
    """A source of its own that forgets rows: events are purged without a delete."""

    def __init__(self, rows: dict[int, int]) -> None:
        super().__init__("events", assumes="k only grows")
        self.rows = rows

    def _since(self, k: Any) -> pa.Table:
        ks = [x for x in sorted(self.rows) if k is None or x > k]
        return pa.table({"k": pa.array(ks, pa.int64()), "v": pa.array([self.rows[x] for x in ks])})

    def read(self, since: Any) -> Any:
        from sverify.io import Batch

        new = self._since(since)
        return Batch(table=new, cursor=max(new["k"].to_pylist(), default=since))

    def restore(self, cursor: Any) -> Any:
        table = self._since(None)
        return table.filter(pa.array([k <= cursor for k in table["k"].to_pylist()]))


@pytest.mark.parametrize("where", [WHERE, None])
def test_a_node_that_also_reads_a_source_that_forgets_rows_stops(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str | None
) -> None:
    """Ruling 573 Q1 asks whether a source of the node forgets rows, not whether that source has
    the `where`: a node over a `where` and a source of its own that purged rows stops too. Without
    the `where` it stops as well, with the stop of ruling 573 for rows the source forgot: the
    forgotten rows cause it, not the entry."""
    from sverify.nodes import SinkKept

    out = str(tmp_path / "out")
    events = _Events({k: k for k in range(1, 7)})

    def node() -> Any:
        @sv.transform(ensures=[_.id > 0], requires={"t": [_.id > 0], "events": [_.k > 0]})
        def joined(t: Any, events: Any) -> Any:
            return t.join(events, t.id == events.k).select("id", "v")

        return (
            DeltaSource(source, name="t", where=where)
            .pipe(joined, events=events)
            .write(DeltaSink(out))
        )

    with monkeypatch.context() as old:
        _host_in_new_york(old)
        _refresh(node())
    held, before = deltalake.DeltaTable(out).to_pyarrow_table(), _version(out)
    events.rows = {k: v for k, v in events.rows.items() if k > 2}  # the source purged k = 1, 2
    with pytest.raises(SinkKept):
        node().refresh()
    assert _version(out) == before
    assert deltalake.DeltaTable(out).to_pyarrow_table().equals(held)


def test_the_ways_out_keep_what_the_source_still_holds(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both ways the stop names compute the node from the source as it is now: row 2, which the
    source lost, is not in either result."""
    import shutil

    out = str(tmp_path / "out")
    with monkeypatch.context() as old:
        _host_in_new_york(old)
        _refresh(_node(source, out))
        _append(source)
        _refresh(_node(source, out))
    deltalake.DeltaTable(source).delete("id = 2")
    fresh = str(tmp_path / "fresh")
    _refresh(_node(source, fresh))  # a new sink
    assert _ids(fresh) == [3, 4]
    shutil.move(out, str(tmp_path / "old"))  # the old table moved away, the same place
    _refresh(_node(source, out))
    assert _ids(out) == [3, 4]
    assert _ids(str(tmp_path / "old")) == [2, 3]  # the old rows stay as the record


def test_a_node_that_reads_the_recomputed_sink_follows(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second node's plan has no zoned column of its own and no `where`; after the first
    is computed again, both hold the rows a fresh run gives."""
    first, second = str(tmp_path / "first"), str(tmp_path / "second")

    def later() -> Any:
        @sv.transform(ensures=[_.id > 0], requires={"t": [_.id > 0]})
        def ids(t: Any) -> Any:
            return t.select("id")

        return DeltaSource(first, name="t").pipe(ids).write(DeltaSink(second))

    with monkeypatch.context() as old:
        _host_in_new_york(old)
        _refresh(_node(source, first, select=("id", "ts")))
        _append(source)
        _refresh(_node(source, first, select=("id", "ts")))
        _refresh(later())
        assert _ids(second) == [2, 3]  # row 4 is missing in both
    _refresh(_node(source, first, select=("id", "ts")))
    _refresh(later())
    assert _ids(first) == [2, 3, 4] == _ids(second)


def test_a_where_with_an_offset_is_still_found(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The workaround (a bound with an offset) applied after the damage must not hide the node:
    its sink still holds the rows the host's zone chose."""
    out = str(tmp_path / "out")
    with monkeypatch.context() as old:
        _host_in_new_york(old)
        _refresh(_node(source, out))
        _append(source)
        _refresh(_node(source, out))
    fixed = "ts >= TIMESTAMPTZ '2026-01-01 00:00:00+00'"
    started = _refresh(_node(source, out, where=fixed))
    # Another `where` is another source key, so the sink is computed again by that alone.
    assert started.startswith("computed"), started
    assert _ids(out) == [2, 3, 4]
