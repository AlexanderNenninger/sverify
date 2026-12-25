"""Sinks that a host outside UTC wrote under a source's `where` on a zoned column
(#5677, ruling 581 Z5): a node whose plan reads a zoned timestamp and whose source has a
`where` is computed again once, never resumed from rows that may be wrong. The old run is
simulated: the host's zone for `filter_rows`, and the digests of the release before the fix."""

from __future__ import annotations

import datetime as d
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import incremental
from sverify.io import DeltaSink, DeltaSource, _common

pytest.importorskip("deltalake")
import deltalake  # noqa: E402

U = d.UTC
SCHEMA = pa.schema([("id", pa.int64()), ("ts", pa.timestamp("us", "UTC"))])
WHERE = "ts >= '2026-01-01'"
BEFORE = incremental.MEANING_CHANGES[:-1]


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


@pytest.fixture
def host_in_new_york(monkeypatch: pytest.MonkeyPatch) -> None:
    """The release before the fix: `filter_rows` read in the host's zone, and a sink's digest
    held no entry of #5677."""
    import duckdb

    def old(table: pa.Table, where: str) -> pa.Table:
        con = duckdb.connect()
        con.execute("SET TimeZone = 'America/New_York'")
        con.register("t", table)
        return con.sql(f"SELECT * FROM t WHERE {where}").fetch_arrow_table().cast(table.schema)

    monkeypatch.setattr(_common, "filter_rows", old)
    monkeypatch.setattr("sverify.io.delta.filter_rows", old)
    monkeypatch.setattr(incremental, "MEANING_CHANGES", BEFORE)
    incremental._changes_of.cache_clear()


def _node(src: str, out: str, where: str | None = WHERE, *, select: Any = ("id",)) -> Any:
    @sv.transform(ensures=[_.id > 0], requires={"t": [_.id > 0]})
    def keep(t: Any) -> Any:
        return t.select(*select)

    return DeltaSource(src, name="t", where=where).pipe(keep).write(DeltaSink(out))


def _refresh(node: Any) -> str:
    return str(node.refresh().nodes[0].started)


def test_a_node_over_a_where_is_computed_again_once(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The transformation never selects `ts`: the plan still reads it, and the `where` is on it."""
    out = str(tmp_path / "out")
    with monkeypatch.context() as old:
        old.setattr(_common, "filter_rows", _common.filter_rows)
        _host_in_new_york(old)
        _refresh(_node(source, out))
        assert _ids(out) == [3]  # row 2 lies before midnight in New York
    started = _refresh(_node(source, out))
    assert "#5677" in started, started
    assert _ids(out) == [2, 3]
    assert _refresh(_node(source, out)).startswith("resumed")


def _host_in_new_york(patch: pytest.MonkeyPatch) -> None:
    import duckdb

    def old(table: pa.Table, where: str) -> pa.Table:
        con = duckdb.connect()
        con.execute("SET TimeZone = 'America/New_York'")
        con.register("t", table)
        return con.sql(f"SELECT * FROM t WHERE {where}").fetch_arrow_table().cast(table.schema)

    patch.setattr("sverify.io.delta.filter_rows", old)
    patch.setattr(incremental, "MEANING_CHANGES", BEFORE)
    incremental._changes_of.cache_clear()


def test_a_node_without_a_where_resumes(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = str(tmp_path / "out")
    with monkeypatch.context() as old:
        _host_in_new_york(old)
        _refresh(_node(source, out, where=None))
    incremental._changes_of.cache_clear()
    assert _refresh(_node(source, out, where=None)).startswith("resumed")


def test_the_refresh_after_a_stopped_one_recomputes_and_succeeds(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Berlin host's run stopped at the deletion (`cannot delete … no such row`): the
    next refresh, with the fix, starts again from the source."""
    out = str(tmp_path / "out")
    with monkeypatch.context() as old:
        _host_in_new_york(old)
        _refresh(_node(source, out))
        deltalake.write_deltalake(
            source,
            _rows([(4, _t(2026, 1, 1, 0, 45)), (6, _t(2025, 12, 31, 23, 45))]),
            mode="append",
        )
        _refresh(_node(source, out))
        deltalake.DeltaTable(source).delete("id = 2 or id = 5")
        with pytest.raises(Exception):  # noqa: B017, PT011 - the old run's own failure
            _refresh(_node(source, out))
    started = _refresh(_node(source, out))
    assert "#5677" in started, started
    assert _ids(out) == [3, 4]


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
        _refresh(later())
        assert _ids(second) == [3]
    _refresh(_node(source, first, select=("id", "ts")))
    _refresh(later())
    assert _ids(first) == [2, 3] == _ids(second)


def test_a_where_with_an_offset_is_still_found(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The workaround (a bound with an offset) applied after the damage must not hide the node:
    its sink still holds the rows the host's zone chose."""
    out = str(tmp_path / "out")
    with monkeypatch.context() as old:
        _host_in_new_york(old)
        _refresh(_node(source, out))
    fixed = "ts >= TIMESTAMPTZ '2026-01-01 00:00:00+00'"
    started = _refresh(_node(source, out, where=fixed))
    assert "#5677" in started, started
